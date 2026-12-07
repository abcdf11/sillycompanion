import asyncio
import base64
import json
import uuid

import pytest
from fastapi.testclient import TestClient

from phoebe_sidecar.app import create_app
from phoebe_sidecar.prompt import DEFAULT_PROMPT_BLOCKS, PromptContext, PromptSettings, assemble_prompt
from phoebe_sidecar.store import Store


@pytest.fixture
def service(tmp_path, monkeypatch):
    async def fake_stream(cfg, messages, cancel):
        yield "[EMOTION:SMUG] Tested."

    monkeypatch.setattr("phoebe_sidecar.app.stream_chat", fake_stream)
    store = Store(tmp_path / "phoebe.db")
    with TestClient(create_app(store, "test-token")) as client:
        yield client, store
    store.close()


def send(ws, type_, payload=None):
    frame = {"v": 1, "type": type_, "id": uuid.uuid4().hex, "payload": payload or {}}
    ws.send_json(frame)
    return frame["id"]


def hello(ws):
    send(ws, "hello", {"client": "studio"})
    assert ws.receive_json()["type"] == "hello.ok"
    snap = ws.receive_json()
    assert snap["type"] == "state.snapshot"
    return snap["payload"]


def until(ws, type_):
    frames = []
    for _ in range(40):
        f = ws.receive_json()
        frames.append(f)
        if f["type"] == type_:
            return frames
    raise AssertionError(f"Missing {type_}: {frames}")


def test_reorderable_blocks_custom_block_authors_note_and_budget_pruning():
    ctx = PromptContext(char="Phoebe", user="Lin", description="Chibi mascot", scenario="Desktop")
    blocks = list(reversed(DEFAULT_PROMPT_BLOCKS)) + [
        {"id": "custom_1", "identifier": "custom_1", "role": "system", "content": "Custom block for {{char}}", "enabled": True, "origin": "custom"}
    ]
    history = [{"role": "user" if i % 2 == 0 else "assistant", "content": f"Turn {i} " + ("word " * 40)} for i in range(10)]
    settings = PromptSettings(
        blocks=blocks,
        tag_instructions=False,
        authors_note="Stay chaotic.",
        authors_note_depth=1,
        authors_note_role="system",
        context_limit=600,
        response_reserve=150,
    )
    assembly = assemble_prompt(ctx, history, settings)
    assert assembly.budget["pruned_messages"] > 0
    assert assembly.token_estimate <= 450
    assert any(m.identifier == "custom_1" and m.content == "Custom block for Phoebe" for m in assembly.messages)
    assert any(m.identifier == "authorsNote" and m.content == "Stay chaotic." for m in assembly.messages)
    # Newest history turn is always retained
    assert any("Turn 9" in m.content for m in assembly.messages)


def test_character_editor_preserves_unknown_fields(service):
    client, store = service
    custom_card = {
        "spec": "chara_card_v2",
        "spec_version": "2.0",
        "custom_top_secret": {"keep": 42},
        "data": {
            "name": "Mina",
            "description": "Original desc",
            "custom_data_field": "preserve-me",
            "extensions": {"third_party_ext": {"flag": True}},
        },
    }
    encoded = base64.b64encode(json.dumps(custom_card).encode("utf-8")).decode("ascii")
    with client.websocket_connect("/ws?token=test-token") as ws:
        hello(ws)
        send(ws, "character.import", {"filename": "mina.json", "data_base64": encoded})
        saved = until(ws, "character.saved")[-1]["payload"]["character"]
        cid = saved["id"]

        send(ws, "character.update", {
            "character_id": cid,
            "patch": {
                "name": "Mina Updated",
                "description": "Edited desc",
                "alternate_greetings": ["Alt 1", "Alt 2"],
                "extensions": {"depth_prompt": {"prompt": "Stay sharp", "depth": 2, "role": "system"}},
            },
        })
        detail = until(ws, "character.detail")[-1]["payload"]["card"]
        assert detail["custom_top_secret"] == {"keep": 42}
        assert detail["data"]["custom_data_field"] == "preserve-me"
        assert detail["data"]["extensions"]["third_party_ext"] == {"flag": True}
        assert detail["data"]["name"] == "Mina Updated"
        assert detail["data"]["alternate_greetings"] == ["Alt 1", "Alt 2"]
        assert detail["data"]["extensions"]["depth_prompt"]["prompt"] == "Stay sharp"


def test_chat_history_branching_and_jsonl_roundtrip(service):
    client, store = service
    with client.websocket_connect("/ws?token=test-token") as ws:
        snap = hello(ws)
        cid = snap["active_character_id"]
        chat_id = snap["active_chat"]["id"]
        msg0 = snap["active_chat"]["messages"][0]
        # Add a second swipe to greeting and a second turn
        store.set_swipe(msg0["id"], 1, "Alternate greeting")
        m_user = store.add_message(chat_id, "user", "First branch point")
        store.add_message(chat_id, "assistant", "Later turn that should not enter branch")

        # Branch at msg0 selecting swipe 0 (excludes user & later assistant message)
        send(ws, "chat.branch", {"chat_id": chat_id, "message_id": msg0["id"], "swipe_index": 0})
        opened = until(ws, "chat.opened")[-1]["payload"]["chat"]
        assert opened["id"] != chat_id
        assert opened["parent_chat_id"] == chat_id
        assert opened["branch_message_id"] == msg0["id"]
        assert opened["branch_swipe_index"] == 0
        assert len(opened["messages"]) == 1
        assert opened["messages"][0]["swipe_count"] == 2
        assert opened["messages"][0]["swipe_id"] == 0
        # Parent chat remains untouched
        assert len(store.messages(chat_id)) == 3

        # JSONL export & import
        send(ws, "chat.export_jsonl", {"chat_id": chat_id})
        exp = until(ws, "chat.exported")[-1]["payload"]
        assert exp["filename"].endswith(".jsonl")
        send(ws, "chat.import_jsonl", {"character_id": cid, "filename": exp["filename"], "data_base64": exp["data_base64"]})
        imp_chat = until(ws, "chat.opened")[-1]["payload"]["chat"]
        assert imp_chat["id"] != chat_id
        assert [m["text"] for m in imp_chat["messages"]] == [m.text for m in store.messages(chat_id)]

        # Rename & delete branch chat
        send(ws, "chat.rename", {"chat_id": opened["id"], "title": "Renamed Branch"})
        chats = until(ws, "chat.list")[-1]["payload"]["chats"]
        assert any(c["id"] == opened["id"] and c["title"] == "Renamed Branch" for c in chats)

        send(ws, "chat.delete_chat", {"chat_id": opened["id"]})
        chats_after = until(ws, "chat.list")[-1]["payload"]["chats"]
        assert all(c["id"] != opened["id"] for c in chats_after)


def test_global_lorebook_activates_in_chat_and_inspector(service):
    client, _store = service
    with client.websocket_connect("/ws?token=test-token") as ws:
        snap = hello(ws)
        chat_id = snap["active_chat"]["id"]

        send(ws, "lorebook.save", {
            "name": "World Lore",
            "enabled": True,
            "book": {
                "entries": [
                    {"uid": 1, "keys": ["obsidian"], "content": "Obsidian Tower floats above the sea.", "position": "before_char", "insertion_order": 100}
                ]
            },
        })
        lb_detail = until(ws, "lorebook.detail")[-1]["payload"]["lorebook"]
        assert lb_detail["name"] == "World Lore"

        send(ws, "chat.send", {"chat_id": chat_id, "text": "Tell me about the obsidian tower."})
        until(ws, "chat.done")

        send(ws, "prompt.inspect", {"chat_id": chat_id})
        inspected = until(ws, "prompt.last")[-1]["payload"]
        assert inspected["lorebook"]["activated"][0]["uid"] == "1"
        assert any("Obsidian Tower floats above the sea." in m["content"] for m in inspected["messages"])
        assert "budget" in inspected

        send(ws, "lorebook.delete", {"lorebook_id": lb_detail["id"]})
        lbs = until(ws, "lorebook.list")[-1]["payload"]["lorebooks"]
        assert lbs == []
