"""Workstream 1: proactive heartbeat cue and opt-in active-window sharing."""

from __future__ import annotations

from fastapi.testclient import TestClient

from phoebe_sidecar.app import create_app
from phoebe_sidecar.store import Store

from test_agent_tools import FakeModel, serve
from test_milestone4 import hello, send, until


def _agent_state_where(ws, ready) -> dict:
    for _ in range(80):
        frame = ws.receive_json()
        if frame["type"] == "agent.state" and ready(frame["payload"]):
            return frame["payload"]
    raise AssertionError("agent state never became ready")


def test_heartbeat_chat_speaks_first_without_a_fake_user_message(tmp_path) -> None:
    model = FakeModel()
    server, base = serve(model)
    store = Store(tmp_path / "phoebe.db")
    try:
        with TestClient(create_app(store, "test-token")) as client:
            with client.websocket_connect("/ws?token=test-token") as ws:
                snap = hello(ws)
                chat_id = snap["active_chat"]["id"]
                before = [m["id"] for m in snap["active_chat"]["messages"]]
                send(ws, "settings.update", {"patch": {"model": "openai/fake", "api_base": base, "heartbeat_allow_chat": True}})
                until(ws, "settings.changed")
                send(ws, "agent.trigger_save", {
                    "name": "Check-in", "kind": "interval", "enabled": True, "interval_sec": 60,
                    "cooldown_sec": 60, "match_pattern": "", "action": "chat", "prompt": "Ask how their day is going.",
                })
                trigger_id = _agent_state_where(ws, lambda st: st["triggers"])["triggers"][0]["id"]
                send(ws, "agent.trigger_run", {"trigger_id": trigger_id})
                done = until(ws, "chat.done")[-1]["payload"]["message"]
                assert done["role"] == "assistant" and done["text"] == "plain answer"

                new_messages = [m for m in store.messages(chat_id) if m.id not in before]
                assert [m.role for m in new_messages] == ["assistant"]  # nobody spoke for the user
                cue = model.requests[-1]["messages"][-1]
                assert cue["role"] == "system"
                assert "proactive moment" in cue["content"] and "Ask how their day is going." in cue["content"]
    finally:
        store.close()
        server.shutdown()


# -- 1a: opt-in active-window sharing ------------------------------------------------

import asyncio
import time
from datetime import datetime

from phoebe_sidecar.app import Hub
from phoebe_sidecar.privacy import PRIVATE_PLACEHOLDER, is_sensitive_title, sanitize_window_title
from phoebe_sidecar.prompt import PromptContext, substitute_macros


def test_window_title_privacy_filter() -> None:
    assert sanitize_window_title("Bitwarden - Vault") == PRIVATE_PLACEHOLDER
    assert sanitize_window_title("Sign in - Google Accounts") == PRIVATE_PLACEHOLDER
    assert sanitize_window_title("Online Banking | MyBank") == PRIVATE_PLACEHOLDER
    assert sanitize_window_title("InPrivate - Microsoft Edge") == PRIVATE_PLACEHOLDER
    assert sanitize_window_title("SillyCompanion") == ""
    assert sanitize_window_title("   \t ") == ""
    assert sanitize_window_title(None) == ""
    # keywords must start a word: "hotpot" is not "otp", "Robank" is not "bank"
    assert not is_sensitive_title("Hotpot recipes - Chrome")
    assert sanitize_window_title("main.py\t-  VS Code\x00") == "main.py - VS Code"
    assert len(sanitize_window_title("x" * 500)) == 200


def _wait_for(predicate, timeout: float = 3.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return
        time.sleep(0.02)
    raise AssertionError("condition never became true")


def test_active_window_is_opt_in_sanitized_and_cleared_by_blindfold(tmp_path) -> None:
    store = Store(tmp_path / "phoebe.db")
    try:
        app = create_app(store, "test-token")
        with TestClient(app) as client:
            hub = app.state.hub
            with client.websocket_connect("/ws?token=test-token") as ws:
                snap = hello(ws)
                assert snap["settings"]["share_active_window"] is False  # off by default

                send(ws, "context.active_window", {"title": "Visual Studio Code"})
                send(ws, "settings.update", {"patch": {"share_active_window": True}})
                until(ws, "settings.changed")
                assert hub.active_window == ""  # ignored while sharing was off

                send(ws, "context.active_window", {"title": "Visual Studio Code"})
                _wait_for(lambda: hub.active_window == "Visual Studio Code")
                assert hub.agent.heartbeat.last_app_title == "Visual Studio Code"

                send(ws, "context.active_window", {"title": "1Password - Vault"})
                _wait_for(lambda: hub.active_window == PRIVATE_PLACEHOLDER)

                send(ws, "settings.update", {"patch": {"pet_blindfold": True}})
                until(ws, "settings.changed")
                assert hub.active_window == ""  # forgotten immediately
                send(ws, "context.active_window", {"title": "Game"})
                send(ws, "settings.update", {"patch": {"pet_blindfold": False}})
                until(ws, "settings.changed")
                assert hub.active_window == ""  # nothing accepted while blindfolded

                send(ws, "context.active_window", {"title": "Game"})
                _wait_for(lambda: hub.active_window == "Game")
                send(ws, "settings.update", {"patch": {"share_active_window": False}})
                until(ws, "settings.changed")
                assert hub.active_window == ""
    finally:
        store.close()


def test_app_change_trigger_fires_and_macro_resolves(tmp_path) -> None:
    async def run() -> None:
        store = Store(tmp_path / "phoebe.db")
        hub = Hub(store)
        try:
            trig_id = store.save_heartbeat_trigger(
                "Coding", "app_change", enabled=True, cooldown_sec=5, match_pattern="code", action="animate",
            )
            store.update_settings({"heartbeat_enabled": True, "heartbeat_quiet_start": 0, "heartbeat_quiet_end": 0})
            noon = datetime(2026, 1, 1, 12, 0)
            hub.agent.note_active_window("Spotify")
            assert await hub.agent.heartbeat.evaluate_once(noon) == []  # pattern mismatch
            hub.agent.note_active_window("main.rs - Visual Studio Code")
            assert await hub.agent.heartbeat.evaluate_once(noon) == [trig_id]
            assert await hub.agent.heartbeat.evaluate_once(noon) == []  # no new change
        finally:
            store.close()

    asyncio.run(run())
    assert substitute_macros("You see {{active_window}}.", PromptContext(char="Phoebe", active_window="Spotify")) == "You see Spotify."
    assert substitute_macros("You see {{active_window}}.", PromptContext(char="Phoebe")) == "You see the desktop."
