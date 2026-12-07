import asyncio
import json
from pathlib import Path

from fastapi.testclient import TestClient
from phoebe_sidecar.app import create_app
from phoebe_sidecar.legacy.signals import QObject, pyqtSignal
from phoebe_sidecar.migration import migrate_legacy
from phoebe_sidecar.store import Store
from test_protocol_chat import hello, send, until


def test_worker_signals_are_per_instance_and_deliver_callbacks():
    class Worker(QObject):
        output = pyqtSignal(str)
    first, second = Worker(), Worker()
    seen = []
    first.output.connect(seen.append)
    second.output.emit("wrong worker")
    first.output.emit("real callback")
    assert seen == ["real callback"]


def test_legacy_migration_is_local_once_and_keeps_capture_disabled(tmp_path, monkeypatch):
    source = tmp_path / "old"
    (source / "brain").mkdir(parents=True)
    (source / "brain" / "SOUL.md").write_text("Original personality", encoding="utf-8")
    settings_dir = tmp_path / "appdata" / "PhoebeChubby"
    settings_dir.mkdir(parents=True)
    (settings_dir / "settings.json").write_text(json.dumps({"gemini_api_key": "test-migrated-secret", "live_voice": "Leda", "pc_control": True, "pc_audio": True}))
    monkeypatch.setenv("APPDATA", str(tmp_path / "appdata"))
    monkeypatch.setenv("PHOEBE_IMPORT_LEGACY", "1")
    monkeypatch.setenv("PHOEBE_LEGACY_ROOT", str(source))
    with_store = Store(tmp_path / "new" / "phoebe.db")
    try:
        migrate_legacy(with_store, with_store.path.parent)
        assert with_store.get_settings({})["gemini_api_key"] == "test-migrated-secret"
        assert "pc_control_enabled" not in with_store.get_settings({})
        copied = with_store.path.parent / "brain" / "SOUL.md"
        assert copied.read_text(encoding="utf-8") == "Original personality"
        copied.write_text("Edited in Studio", encoding="utf-8")
        migrate_legacy(with_store, with_store.path.parent)
        assert copied.read_text(encoding="utf-8") == "Edited in Studio"
    finally:
        with_store.close()


def test_default_services_are_off_and_blindfold_refuses_capture(tmp_path):
    store = Store(tmp_path / "phoebe.db")
    app = create_app(store, "test-token")
    with TestClient(app) as client, client.websocket_connect("/ws?token=test-token") as ws:
        snapshot = hello(ws)
        assert not any(snapshot["companion"][key] for key in ("live", "voice", "web", "screen", "pc_audio", "mic"))
        assert app.state.hub.companion.run_pc("click", {"x": 1, "y": 1})["ok"] is False
        send(ws, "settings.update", {"patch": {"pet_blindfold": True}})
        until(ws, "settings.changed")
        until(ws, "companion.state")
        send(ws, "companion.control", {"action": "check_screen"})
        frame = until(ws, "companion.state")[-1]
        assert "blindfold" in frame["payload"]["status"].lower()
        assert frame["payload"]["screen"] is False
        assert app.state.hub.companion.analyst is None
    store.close()


def test_approvals_are_one_shot_and_revocable(tmp_path):
    store = Store(tmp_path / "phoebe.db")
    app = create_app(store, "test-token")
    with TestClient(app) as client, client.websocket_connect("/ws?token=test-token") as ws:
        hello(ws)
        runtime = app.state.hub.companion
        future = client.portal.start_task_soon(runtime.approval, "type_text", {"text": "A proposed change"})
        requested = until(ws, "companion.state")[-1]["payload"]["approvals"][0]
        send(ws, "approval.decide", {"call_id": requested["id"], "allow": False})
        assert future.result(timeout=2) is False
        send(ws, "approval.decide", {"call_id": requested["id"], "allow": True})
        assert until(ws, "error")[-1]["payload"]["message"]
        future = client.portal.start_task_soon(runtime.approval, "click", {"x": 1, "y": 1})
        requested = None
        for _ in range(10):
            frame = until(ws, "companion.state")[-1]
            if frame["payload"]["approvals"]:
                requested = frame["payload"]["approvals"][0]
                break
        assert requested is not None
        send(ws, "settings.update", {"patch": {"pc_control_enabled": False}})
        assert future.result(timeout=2) is False
    store.close()


def test_pet_slash_commands_do_not_call_a_model(tmp_path, monkeypatch):
    async def forbidden(*_args):
        raise AssertionError("Local pet commands must not call a model")
    monkeypatch.setattr("phoebe_sidecar.app.stream_chat", forbidden)
    store = Store(tmp_path / "phoebe.db")
    with TestClient(create_app(store, "test-token")) as client, client.websocket_connect("/ws?token=test-token") as ws:
        chat = hello(ws)["active_chat"]
        send(ws, "chat.send", {"chat_id": chat["id"], "text": "/roll 2d1"})
        assert until(ws, "chat.message")[-1]["payload"]["message"]["text"] == "2d1: 2"
        send(ws, "chat.send", {"chat_id": chat["id"], "text": "/walk"})
        assert until(ws, "settings.changed")[-1]["payload"]["settings"]["pet_roam"] is True
        until(ws, "chat.message")
        send(ws, "chat.send", {"chat_id": chat["id"], "text": "/clear"})
        assert until(ws, "chat.opened")[-1]["payload"]["chat"]["id"] != chat["id"]
        assert store.messages(chat["id"])
    store.close()
