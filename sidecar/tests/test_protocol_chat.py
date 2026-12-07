import asyncio
import base64
import json
import uuid

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from phoebe_sidecar.app import create_app
from phoebe_sidecar.store import Store


@pytest.fixture
def service(tmp_path, monkeypatch):
    async def fake_stream(cfg, messages, cancel):
        for delta in ("[EMO", "TION:HAPPY] Hello ", "[ACTION:WAVE]", "friend!"):
            if cancel.is_set():
                break
            yield delta
            await asyncio.sleep(0)
    monkeypatch.setattr("phoebe_sidecar.app.stream_chat", fake_stream)
    store = Store(tmp_path / "phoebe.db")
    with TestClient(create_app(store, "test-token")) as client:
        yield client, store
    store.close()


def send(ws, type_, payload=None, **overrides):
    frame = {"v": 1, "type": type_, "id": uuid.uuid4().hex, "payload": payload or {}}
    frame.update(overrides)
    ws.send_json(frame)
    return frame["id"]


def hello(ws, client="studio"):
    send(ws, "hello", {"client": client})
    until(ws, "hello.ok")
    frame = ws.receive_json()
    assert frame["type"] == "state.snapshot"
    return frame["payload"]


def until(ws, type_):
    frames = []
    for _ in range(40):
        frame = ws.receive_json()
        frames.append(frame)
        if frame["type"] == type_:
            return frames
    raise AssertionError(f"No {type_}: {frames}")


def test_two_windows_stream_the_same_chat_and_inspect_request(service):
    client, store = service
    with client.websocket_connect("/ws?token=test-token") as studio, client.websocket_connect("/ws?token=test-token") as pet:
        snapshot = hello(studio)
        assert hello(pet, "pet")["active_chat"]["id"] == snapshot["active_chat"]["id"]
        chat_id = snapshot["active_chat"]["id"]
        send(studio, "chat.send", {"chat_id": chat_id, "text": "Hello, Phoebe"})
        frames = until(studio, "chat.done")
        pet_frames = until(pet, "chat.done")
        assert frames == pet_frames
        reply = frames[-1]["payload"]["message"]
        assert reply["text"] == "Hello friend!"
        assert reply["emotion"] == "HAPPY"
        assert reply["actions"] == ["WAVE"]
        assert store.get_message(reply["id"]).text == "Hello friend!"
        assert {e["type"] for e in frames} >= {"chat.token", "avatar.action", "avatar.emotion"}
        send(studio, "prompt.inspect", {"chat_id": chat_id})
        prompt = studio.receive_json()["payload"]
        assert prompt["request"]["messages"][-1]["content"] == "Hello, Phoebe"
        assert "api_key" not in prompt["request"]
        send(studio, "chat.regenerate", {"chat_id": chat_id, "message_id": reply["id"]})
        regenerated = until(studio, "chat.done")[-1]["payload"]["message"]
        until(pet, "chat.done")
        assert regenerated["swipe_count"] == 2
        send(studio, "chat.swipe", {"chat_id": chat_id, "message_id": reply["id"], "index": 0})
        assert studio.receive_json()["payload"]["message"]["swipe_id"] == 0


def test_authentication_and_origin_checks(service):
    client, store = service
    for url, headers in [("/ws?token=wrong", {}), ("/ws?token=test-token", {"origin": "https://untrusted.example"})]:
        with pytest.raises(WebSocketDisconnect):
            with client.websocket_connect(url, headers=headers):
                pass
    character_id = store.list_characters()[0]["id"]
    assert client.get(f"/avatar/{character_id}").status_code == 401
    response = client.get(f"/avatar/{character_id}?token=test-token", headers={"origin": "http://127.0.0.1:1420"})
    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == "http://127.0.0.1:1420"


def test_validation_and_secret_redaction(service):
    client, _ = service
    with client.websocket_connect("/ws?token=test-token") as ws:
        hello(ws)
        for raw in ('[]', 'null', '{"v":2,"type":"hello"}', '{"v":1,"type":"hello","payload":[]}'):
            ws.send_text(raw)
            assert ws.receive_json()["type"] == "error"
        for patch in ({"temperature": -1}, {"max_tokens": 0}, {"top_p": "invalid"}, {"unknown": True}):
            send(ws, "settings.update", {"patch": patch})
            assert ws.receive_json()["type"] == "error"
        send(ws, "settings.update", {"patch": {"api_key": "private-test-value", "temperature": 0.5}})
        updated = ws.receive_json()
        assert updated["payload"]["settings"]["api_key"] is True
        assert "private-test-value" not in json.dumps(updated)
        assert hello(ws)["settings"]["temperature"] == 0.5


def test_cross_chat_edits_and_invalid_import_are_rejected(service):
    client, store = service
    with client.websocket_connect("/ws?token=test-token") as ws:
        snapshot = hello(ws)
        chat = snapshot["active_chat"]
        other = store.create_chat(chat["character_id"], "Other chat")
        target = chat["messages"][0]
        for type_, extra in [("chat.edit", {"text": "tampered"}), ("chat.delete", {}), ("chat.swipe", {"index": 0}), ("chat.regenerate", {})]:
            send(ws, type_, {"chat_id": other, "message_id": target["id"], **extra})
            assert ws.receive_json()["type"] == "error"
            assert store.get_message(target["id"]).text == target["text"]
        send(ws, "character.import", {"filename": "bad.json", "data_base64": "%%%%"})
        assert ws.receive_json()["type"] == "error"
        send(ws, "character.import", {"filename": "new.json", "data_base64": base64.b64encode(b'{"name":"Test Import"}').decode()})
        assert ws.receive_json()["payload"]["character"]["name"] == "Test Import"


def test_busy_chat_rejects_additional_sends_and_stops(service, monkeypatch):
    client, store = service
    async def blocked(cfg, messages, cancel):
        yield "Waiting"
        await cancel.wait()
    monkeypatch.setattr("phoebe_sidecar.app.stream_chat", blocked)
    with client.websocket_connect("/ws?token=test-token") as ws:
        chat = hello(ws)["active_chat"]
        send(ws, "chat.send", {"chat_id": chat["id"], "text": "First"})
        until(ws, "chat.token")
        with client.websocket_connect("/ws?token=test-token") as reconnected:
            snapshot = hello(reconnected, "pet")
            assert snapshot["active_chat"]["messages"][-1]["text"] == "Waiting"
            assert snapshot["generating_chat_ids"] == [chat["id"]]
        send(ws, "chat.send", {"chat_id": chat["id"], "text": "Second"})
        assert ws.receive_json()["type"] == "error"
        assert sum(m.role == "user" for m in store.messages(chat["id"])) == 1
        send(ws, "chat.stop", {"chat_id": chat["id"]})
        assert until(ws, "chat.done")[-1]["payload"]["stopped"] is True
