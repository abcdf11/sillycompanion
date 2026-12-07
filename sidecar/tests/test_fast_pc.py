"""Tests for Two-Tier Computer Control (Tier 1 Fast Local PC Actions + Tier 2 OpenClaw)."""

from __future__ import annotations

import asyncio
import json
import sys
import types
import uuid
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from phoebe_sidecar.agent import fast_pc as fast_pc_mod
from phoebe_sidecar.agent.openclaw import OPENCLAW_LIVE_TOOLS
from phoebe_sidecar.agent.tools import TOOL_USE_GUIDANCE
from phoebe_sidecar.app import Hub, create_app
from phoebe_sidecar.cards import normalize_card
from phoebe_sidecar.legacy import pc_control as pc_control_mod
from phoebe_sidecar.legacy.pc_control import build_target_url, launch_app_fast
from phoebe_sidecar.store import Store


def test_build_target_url_sites_and_safety() -> None:
    assert build_target_url("lofi hip hop", "youtube") == "https://www.youtube.com/results?search_query=lofi+hip+hop"
    assert build_target_url("", "youtube") == "https://www.youtube.com/"
    assert build_target_url("tauri v2", "google") == "https://www.google.com/search?q=tauri+v2"
    assert build_target_url("fastapi", "github") == "https://github.com/search?q=fastapi"
    assert build_target_url("python", "wikipedia") == "https://en.wikipedia.org/w/index.php?search=python"
    assert build_target_url("github.com/abcdf11") == "https://github.com/abcdf11"
    assert build_target_url("https://example.com/a?b=1") == "https://example.com/a?b=1"
    with pytest.raises(ValueError):
        build_target_url("javascript:alert(1)")
    with pytest.raises(ValueError):
        build_target_url("file:///C:/Windows/win.ini")


@pytest.mark.parametrize("decision", ["approve", "deny", "stop", "disabled", "browser_failure"])
def test_explicit_youtube_request_uses_local_approval_without_a_model(tmp_path, monkeypatch, decision):
    store = Store(tmp_path / "open_youtube.db")
    store.update_settings({"pc_control_enabled": decision != "disabled", "backend": "llamacpp", "api_mode": "text"})
    launched: list[str] = []

    async def unexpected_model(*args, **kwargs):
        pytest.fail("The explicit YouTube request must not reach model generation")

    def open_browser(url):
        launched.append(url)
        return decision != "browser_failure"

    monkeypatch.setattr(Hub, "generate", unexpected_model)
    monkeypatch.setattr(pc_control_mod.webbrowser, "open", open_browser)

    with TestClient(create_app(store, "test-token")) as client, client.websocket_connect("/ws?token=test-token") as ws:
        def send(kind, **payload):
            ws.send_json({"v": 1, "type": kind, "id": uuid.uuid4().hex, "payload": payload})

        send("hello", client="studio")
        assert ws.receive_json()["type"] == "hello.ok"
        chat_id = ws.receive_json()["payload"]["active_chat"]["id"]
        send("chat.send", chat_id=chat_id, text="Open YouTube in the browser")
        result = None
        approved = []
        for _ in range(20):
            frame = ws.receive_json()
            if frame["type"] == "agent.state" and frame["payload"]["approvals"] and not approved:
                assert not launched
                request = frame["payload"]["approvals"][0]
                approved.append(request["call_id"])
                assert request["tool"] == "fast_pc.open_url"
                assert request["arguments"]["parameters"] == {"url_or_search": "", "site": "youtube"}
                if decision == "stop":
                    send("chat.stop", chat_id=chat_id)
                else:
                    send("agent.approval_decide", call_id=request["call_id"], allow=decision != "deny")
            if frame["type"] == "chat.done":
                result = frame["payload"]
                break
        assert result is not None
        expected = {
            "approve": "Opened YouTube in your default browser.",
            "deny": "YouTube was not opened.",
            "stop": "Opening YouTube was cancelled.",
            "disabled": "Enable Fast local PC actions",
            "browser_failure": "The default browser could not be opened.",
        }
        assert result["message"]["text"].startswith(expected[decision])
        assert result["stopped"] == (decision == "stop")
        assert launched == (["https://www.youtube.com/"] if decision in ("approve", "browser_failure") else [])
    store.close()


def test_launch_app_fast_validation_direct_and_fallback() -> None:
    with pytest.raises(ValueError):
        launch_app_fast("notepad & calc")
    with pytest.raises(ValueError):
        launch_app_fast("notepad\ncalc")

    launched: list[list[str]] = []
    fallback_calls: list[str] = []

    class _DummyProc:
        pass

    def _fake_popen(cmd: list[str], **_kw: Any) -> _DummyProc:
        launched.append(cmd)
        return _DummyProc()

    with (
        patch.object(pc_control_mod, "IS_WIN", True),
        patch.object(pc_control_mod.shutil, "which", side_effect=lambda c: r"C:\Windows\System32\notepad.exe" if c.lower() == "notepad.exe" else None),
        patch.object(pc_control_mod.subprocess, "Popen", side_effect=_fake_popen),
    ):
        msg = launch_app_fast("notepad", fallback_start_menu=lambda n: fallback_calls.append(n) or "fallback")
    assert "directly" in msg
    assert launched == [[r"C:\Windows\System32\notepad.exe"]]
    assert fallback_calls == []

    with (
        patch.object(pc_control_mod, "IS_WIN", True),
        patch.object(pc_control_mod.shutil, "which", return_value=None),
        patch.object(pc_control_mod, "get_active_window_title", return_value="Visual Studio Code"),
    ):
        msg2 = launch_app_fast("obscure_app_xyz", fallback_start_menu=lambda n: fallback_calls.append(n) or f"fallback:{n}")
    assert msg2 == "fallback:obscure_app_xyz"
    assert fallback_calls == ["obscure_app_xyz"]


def test_fast_pc_agent_approvals_blindfold_and_sensitive_window(tmp_path: Path) -> None:
    store = Store(tmp_path / "fast_pc.db")
    hub = Hub(store)

    async def _noop_broadcast(*_args, **_kw) -> None:
        return None

    hub.broadcast = _noop_broadcast  # type: ignore[method-assign]

    ran: list[tuple[str, dict[str, Any]]] = []

    class _FakeController:
        def run(self, name: str, args: dict[str, Any]) -> dict[str, Any]:
            ran.append((name, dict(args)))
            if name == "list_windows":
                return {"ok": True, "result": "Google Chrome\nVisual Studio Code"}
            return {"ok": True, "result": f"ok:{name}"}

    hub.agent.fast_pc._controller = _FakeController()  # type: ignore[assignment]

    async def _approve_next(allow: bool) -> None:
        for _ in range(100):
            pending = hub.agent.broker.pending_views()
            if pending:
                await hub.agent.broker.decide(pending[0]["call_id"], allow)
                return
            await asyncio.sleep(0.01)
        raise AssertionError("No approval request appeared")

    async def _run() -> None:
        # 1. Disabled by default
        res_off = await hub.agent.fast_pc.execute_tool("open_url", {"url_or_search": "cats", "site": "youtube"})
        assert res_off.get("is_error") is True
        assert "disabled" in str(res_off.get("error")).lower()
        assert hub.agent.broker.pending_views() == []

        store.update_settings({"pc_control_enabled": True, "pet_blindfold": False, "share_active_window": True})

        # 2. open_url runs even while SillyCompanion Studio is focused once approved
        with patch.object(fast_pc_mod, "get_active_window_title", return_value="SillyCompanion Studio"):
            task = asyncio.create_task(
                hub.agent.fast_pc.execute_tool("open_url", {"url_or_search": "python asyncio", "site": "youtube"})
            )
            await _approve_next(True)
            res_ok = await task
        assert res_ok == {"allowed": True, "text": "ok:open_url"}
        assert ran[-1] == ("open_url", {"url_or_search": "python asyncio", "site": "youtube"})

        # 3. Denied action does not execute
        prev_len = len(ran)
        task_deny = asyncio.create_task(hub.agent.fast_pc.execute_tool("open_app", {"name": "notepad"}))
        await _approve_next(False)
        res_deny = await task_deny
        assert res_deny.get("allowed") is False
        assert len(ran) == prev_len

        # 4. Foreground click refuses sensitive & Phoebe/SillyCompanion windows
        def _fake_get_fg() -> int:
            return 1234

        def _fake_set_fg(_h: Any) -> int:
            return 1

        fake_user32 = types.SimpleNamespace(GetForegroundWindow=_fake_get_fg, SetForegroundWindow=_fake_set_fg)
        fake_ctypes = types.SimpleNamespace(c_void_p=object(), windll=types.SimpleNamespace(user32=fake_user32))

        with (
            patch.object(fast_pc_mod.sys, "platform", "win32"),
            patch.object(fast_pc_mod, "ctypes", fake_ctypes),
            patch.object(fast_pc_mod, "get_active_window_title", return_value="1Password - Vault"),
        ):
            res_sens = await hub.agent.fast_pc.execute_tool("click", {"x": 100, "y": 200})
        assert res_sens.get("is_error") is True
        assert "sensitive" in str(res_sens.get("error")).lower()

        with (
            patch.object(fast_pc_mod.sys, "platform", "win32"),
            patch.object(fast_pc_mod, "ctypes", fake_ctypes),
            patch.object(fast_pc_mod, "get_active_window_title", return_value="Phoebe Studio"),
        ):
            res_self = await hub.agent.fast_pc.execute_tool("click", {"x": 100, "y": 200})
        assert res_self.get("is_error") is True

        # 5. list_windows obeys blindfold and share_active_window
        res_lw = await hub.agent.fast_pc.execute_tool("list_windows", {})
        assert res_lw == {"allowed": True, "text": "Google Chrome\nVisual Studio Code"}

        store.update_settings({"pet_blindfold": True})
        res_bf = await hub.agent.fast_pc.execute_tool("list_windows", {})
        assert res_bf.get("allowed") is False

    asyncio.run(_run())
    store.close()


def test_chat_two_tier_routes_fast_pc_and_reserves_openclaw(tmp_path: Path) -> None:
    store = Store(tmp_path / "chat_two_tier.db")
    cid = store.save_character(normalize_card({"name": "Phoebe"}), b"")
    store.update_settings(
        {
            "active_character_id": cid,
            "model": "openai/gpt-4o",
            "pc_control_enabled": True,
            "openclaw_enabled": True,
        }
    )
    hub = Hub(store)

    async def _noop_broadcast(*_args, **_kw) -> None:
        return None

    hub.broadcast = _noop_broadcast  # type: ignore[method-assign]
    chat_id = hub.ensure_chat(cid)
    store.add_message(chat_id, "user", "Open YouTube and search lofi hip hop")

    ran_pc: list[tuple[str, dict[str, Any]]] = []
    ran_oc: list[str] = []
    recorded_tools: list[list[str]] = []
    recorded_wires: list[list[dict[str, Any]]] = []

    class _FakeController:
        def run(self, name: str, args: dict[str, Any]) -> dict[str, Any]:
            ran_pc.append((name, dict(args)))
            return {"ok": True, "result": "opened https://www.youtube.com/results?search_query=lofi+hip+hop"}

    hub.agent.fast_pc._controller = _FakeController()  # type: ignore[assignment]

    async def _fake_stream_events(_cfg, wire, _cancel, tools=None):
        recorded_wires.append([dict(m) for m in wire])
        recorded_tools.append([t["function"]["name"] for t in (tools or [])])
        has_tool_msg = any(m.get("role") == "tool" for m in wire)
        if not has_tool_msg:
            yield {
                "type": "tool_calls",
                "calls": [
                    {
                        "id": "call_fast_1",
                        "name": "pc_open_url",
                        "arguments": json.dumps({"url_or_search": "lofi hip hop", "site": "youtube"}),
                    }
                ],
            }
        else:
            yield {"type": "text", "delta": "Opened lofi hip hop on YouTube!"}

    async def _fake_oc(goal: str, **_kw) -> dict[str, Any]:
        ran_oc.append(goal)
        return {"ok": True, "output": "oc"}

    async def _auto_approve() -> None:
        for _ in range(100):
            pending = hub.agent.broker.pending_views()
            if pending:
                await hub.agent.broker.decide(pending[0]["call_id"], True)
                return
            await asyncio.sleep(0.01)

    async def _run() -> None:
        with (
            patch("phoebe_sidecar.app.supports_tools", return_value=True),
            patch("phoebe_sidecar.app.stream_chat_events", side_effect=_fake_stream_events),
            patch.object(hub.agent.openclaw, "execute_task", side_effect=_fake_oc),
        ):
            approver = asyncio.create_task(_auto_approve())
            await hub.generate(chat_id, hub.reserve(chat_id))
            await approver

    asyncio.run(_run())
    assert "pc_open_url" in recorded_tools[0]
    assert "pc_open_app" in recorded_tools[0]
    assert "pc_media_control" in recorded_tools[0]
    assert "openclaw_do_task" in recorded_tools[0]
    assert "pc_*" in TOOL_USE_GUIDANCE and "openclaw_do_task" in TOOL_USE_GUIDANCE
    assert ran_pc == [("open_url", {"url_or_search": "lofi hip hop", "site": "youtube"})]
    assert ran_oc == []
    msg = store.messages(chat_id)[-1]
    assert msg.text == "Opened lofi hip hop on YouTube!"
    assert msg.view()["tool_steps"][0]["tool"] == "fast_pc.open_url"
    assert msg.view()["tool_steps"][0]["status"] == "done"
    store.close()


def test_live_start_with_both_pc_control_and_openclaw_attaches_two_tier_persona(tmp_path: Path) -> None:
    store = Store(tmp_path / "live_two_tier.db")
    store.update_settings(
        {
            "gemini_api_key": "fake-gem-key",
            "pc_control_enabled": True,
            "openclaw_enabled": True,
        }
    )
    hub = Hub(store)

    async def _noop_broadcast(*_args, **_kw) -> None:
        return None

    hub.broadcast = _noop_broadcast  # type: ignore[method-assign]
    created: list[Any] = []

    class _DummySig:
        def connect(self, _cb: Any) -> None:
            return None

    class _FakeLive:
        def __init__(self, api_key: str, model: str, voice: str, *, controller: Any = None, **_kw: Any) -> None:
            self.controller = controller
            self.persona = ""
            self.vision_tool = None
            self.extra_tools: list[Any] = []
            self.status_changed = _DummySig()
            self.error_occurred = _DummySig()
            self.speaking_state_changed = _DummySig()
            self.listening_state_changed = _DummySig()
            self.user_turn_done = _DummySig()
            self.reply_partial = _DummySig()
            self.reply_done = _DummySig()
            self.action_performed = _DummySig()
            self.mic_status_changed = _DummySig()
            created.append(self)

        def start(self) -> None:
            return None

        def shutdown(self) -> None:
            return None

    fake_live_mod = types.ModuleType("phoebe_sidecar.legacy.live_brain")
    fake_live_mod.LiveBrain = _FakeLive  # type: ignore[attr-defined]
    fake_bw_mod = types.ModuleType("phoebe_sidecar.legacy.brain_workspace")
    fake_bw_mod.MEMORY_TOOLS = []  # type: ignore[attr-defined]
    fake_bw_mod.build_persona = lambda extra="": ""  # type: ignore[attr-defined]
    fake_sa_mod = types.ModuleType("phoebe_sidecar.legacy.screen_analyst")
    fake_sa_mod.CODE_TOOL = {"name": "write_code_on_screen"}  # type: ignore[attr-defined]

    async def _run() -> None:
        with patch.dict(
            sys.modules,
            {
                "phoebe_sidecar.legacy.live_brain": fake_live_mod,
                "phoebe_sidecar.legacy.brain_workspace": fake_bw_mod,
                "phoebe_sidecar.legacy.screen_analyst": fake_sa_mod,
            },
        ):
            await hub.companion.control("start_live")

    asyncio.run(_run())
    assert len(created) == 1
    live = created[0]
    assert live.controller is not None
    assert any(decls is OPENCLAW_LIVE_TOOLS for decls, _handler in live.extra_tools)
    assert "Two-tier computer control is active" in live.persona
    store.close()
