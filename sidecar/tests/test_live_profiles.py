from __future__ import annotations

import asyncio
import json
import uuid
from urllib.parse import parse_qs, urlsplit

import pytest
from fastapi.testclient import TestClient
from websockets.asyncio.server import serve

from phoebe_sidecar.app import Hub, create_app
from phoebe_sidecar.cards import normalize_card
from phoebe_sidecar.legacy.live_brain import _Player
from phoebe_sidecar.realtime import RealtimeBrain
from phoebe_sidecar.store import Store


def seed_chat(store):
    card = normalize_card({"name": "Mina", "description": "{{char}} maps the stars."})
    card["data"]["character_book"] = {"entries": [
        {"keys": ["coffee"], "content": "The hidden cafe serves moon coffee."},
    ]}
    character = store.save_character(card, b"")
    store.save_lorebook("Sky", {"entries": [
        {"constant": True, "content": "The station floats above the city."},
    ]})
    store.update_settings({
        "active_character_id": character, "persona_description": "{{user}} is a pilot.",
        "user_name": "Jules", "lorebook_scan_depth": 1,
    })
    return store.create_chat(character, "Voice test")


async def wait_until(predicate):
    async with asyncio.timeout(5):
        while not predicate():
            await asyncio.sleep(0.015)


@pytest.mark.parametrize("protocol", ["openai", "grok"])
def test_native_realtime_context_before_audio_response(tmp_path, monkeypatch, protocol):
    monkeypatch.setattr(RealtimeBrain, "_open_mic", lambda self: True)
    monkeypatch.setattr(_Player, "start", lambda self: None)
    store = Store(tmp_path / "live.db")
    chat_id = seed_chat(store)
    hub = Hub(store)
    received = []
    utterances = iter(("Tell me about the coffee.", "Open YouTube in the browser."))

    async def provider(ws):
        assert parse_qs(urlsplit(ws.request.path).query) == {"model": ["custom-model"]}
        assert ws.request.headers["Authorization"] == "Bearer test-key"

        async def emit(event_type, **fields):
            await ws.send(json.dumps({"type": event_type, **fields}))

        async for line in ws:
            event = json.loads(line)
            received.append(event)
            if event["type"] == "session.update":
                await emit("session.updated")
            elif event["type"] == "input_audio_buffer.commit":
                await emit("input_audio_buffer.committed", item_id="voice")
                await emit("conversation.item.input_audio_transcription.completed", item_id="voice", transcript=next(utterances))
            elif event["type"] == "response.create":
                await emit("response.output_audio_transcript.done", transcript="Here is the reply.")
                await emit("response.done", response={"status": "completed"})

    async def run():
        async with serve(provider, "127.0.0.1", 0) as server:
            port = server.sockets[0].getsockname()[1]
            store.update_settings({"live_profile_id": "profile", "live_profiles": [{
                "id": "profile", "name": "Test Voice", "protocol": protocol, "model": "custom-model",
                "voice": "custom-voice", "endpoint": f"ws://127.0.0.1:{port}/v1/realtime", "api_key": "test-key",
            }]})
            hub.companion.loop = asyncio.get_running_loop()
            await hub.companion.control("start_live", chat_id=chat_id)
            try:
                live = hub.companion.live
                await wait_until(lambda: live.is_connected)
                await hub.companion.control("ptt_start")
                for _ in range(5):
                    live._mic_queue.put_nowait(b"\x01\x05" * 512)
                await hub.companion.control("ptt_stop")
                await wait_until(lambda: len(store.messages(chat_id)) == 2)
                await wait_until(lambda: not live.is_busy)

                store.add_message(chat_id, "user", "Where is the station?")
                hub.companion.send_live_text(chat_id, "Where is the station?")
                await wait_until(lambda: len(store.messages(chat_id)) == 4)
                await wait_until(lambda: not live.is_busy)

                await hub.companion.control("ptt_start")
                for _ in range(5):
                    live._mic_queue.put_nowait(b"\x01\x05" * 512)
                await hub.companion.control("ptt_stop")
                await wait_until(lambda: len(store.messages(chat_id)) == 6)
                await wait_until(lambda: not live.is_busy)
            finally:
                await hub.companion.close()

    asyncio.run(run())
    initial, spoken, typed = [item["session"] for item in received if item["type"] == "session.update"]
    assert "Mina maps the stars." in initial["instructions"]
    assert "Jules is a pilot." in initial["instructions"]
    assert "station floats above the city" in initial["instructions"]
    assert "moon coffee" not in initial["instructions"]
    assert "moon coffee" in spoken["instructions"]
    assert "moon coffee" not in typed["instructions"]
    events = [item["type"] for item in received]
    assert events.count("response.create") == 2
    commit = events.index("input_audio_buffer.commit")
    assert "input_audio_buffer.append" in events[:commit]
    assert events[commit + 1:commit + 3] == ["session.update", "response.create"]
    if protocol == "grok":
        assert initial["audio"]["input"]["transcription"]["model"] == "grok-transcribe"
        assert initial["turn_detection"] is None
    else:
        assert initial["type"] == "realtime"
        assert initial["audio"]["input"]["turn_detection"] is None
    assert store.messages(chat_id)[0].text == "Tell me about the coffee."
    assert store.messages(chat_id)[-1].text.startswith("Enable Fast local PC actions")
    store.close()


@pytest.mark.parametrize("model", ["ollama_chat/qwen3", "openai/gpt-4.1-mini"])
def test_chat_model_voice_uses_existing_model_persona_and_lore(tmp_path, monkeypatch, model):
    store = Store(tmp_path / "voice.db")
    chat_id = seed_chat(store)
    store.update_settings({"live_profile_id": "chat", "model": model, "voice_enabled": False})
    hub = Hub(store)
    calls = []
    spoken = []

    async def stream(cfg, messages, cancel):
        calls.append((cfg.model, messages))
        yield "Welcome, pilot."

    monkeypatch.setattr("phoebe_sidecar.app.stream_chat", stream)
    monkeypatch.setattr(hub.companion.voice_manager, "speak", lambda text, settings: spoken.append(text))

    async def run():
        await hub.companion.control("start_live", chat_id=chat_id)
        await hub.companion.submit_transcript("Tell me about the coffee.")
        await asyncio.gather(*hub.tasks)
        await hub.companion.close()

    asyncio.run(run())
    assert calls[0][0] == model
    prompt = "\n".join(message["content"] for message in calls[0][1])
    assert "Mina maps the stars." in prompt and "Jules is a pilot." in prompt
    assert "moon coffee" in prompt and "station floats above the city" in prompt
    assert spoken == ["Welcome, pilot."]
    store.close()


def test_live_profile_wire_masks_keys_and_updates_selection(tmp_path):
    store = Store(tmp_path / "profiles.db")
    request = {"name": "OpenAI", "protocol": "openai", "model": "custom-model", "voice": "marin", "api_key": "test-model-key"}

    def send(ws, event_type, payload):
        ws.send_json({"v": 1, "type": event_type, "id": uuid.uuid4().hex, "payload": payload})
        return ws.receive_json()

    with TestClient(create_app(store, "token")) as client, client.websocket_connect("/ws?token=token") as ws:
        rejected = send(ws, "live.profile.save", {**request, "endpoint": "ws://example.com/live"})
        assert rejected["type"] == "error"
        saved = send(ws, "live.profile.save", request)
        assert saved["type"] == "settings.changed"
        settings = saved["payload"]["settings"]
        profile = settings["live_profiles"][0]
        assert settings["live_profile_id"] == profile["id"] and profile["has_api_key"]
        assert "test-model-key" not in json.dumps(saved)

        request.pop("api_key")
        updated = send(ws, "live.profile.save", {**request, "id": profile["id"], "model": "second-model"})
        assert updated["payload"]["settings"]["live_profiles"][0]["has_api_key"]
        moved = send(ws, "live.profile.save", {**request, "id": profile["id"], "endpoint": "wss://realtime.example.com/live"})
        assert not moved["payload"]["settings"]["live_profiles"][0]["has_api_key"]
        deleted = send(ws, "live.profile.delete", {"id": profile["id"]})
        assert deleted["payload"]["settings"]["live_profiles"] == []
        assert deleted["payload"]["settings"]["live_profile_id"] == ""
    store.close()
