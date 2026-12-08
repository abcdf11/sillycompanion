"""Tests for complex multi-step agent execution, Vision-GUI tools, task-scoped grants, and OpenClaw timeout."""

from __future__ import annotations

import asyncio
import json
import uuid
from pathlib import Path
from typing import Any
from unittest.mock import patch

from fastapi.testclient import TestClient

from phoebe_sidecar.agent import fast_pc as fast_pc_mod
from phoebe_sidecar.app import Hub, create_app
from phoebe_sidecar.cards import normalize_card
from phoebe_sidecar.legacy.pc_control import TOOL_DECLARATIONS, PcController
from phoebe_sidecar.store import Store


def test_permission_broker_task_scoped_session_grants(tmp_path: Path) -> None:
    store = Store(tmp_path / "scopes.db")
    hub = Hub(store)

    async def _run() -> None:
        task_a = store.create_agent_task("chat", "Multi-step task A")
        task_b = store.create_agent_task("chat", "Separate task B")

        # Approve first call with a 10-minute task-scoped grant on fast_pc
        req_task = asyncio.create_task(
            hub.agent.broker.request_and_wait(
                task_a,
                "fast_pc.screenshot",
                {"max_width": 1024},
                scope="fast_pc",
                risk="read_only",
                reason="Capture screen",
            )
        )
        for _ in range(50):
            pending = hub.agent.broker.pending_views()
            if pending:
                await hub.agent.broker.decide(pending[0]["call_id"], True, grant_scope_sec=600)
                break
            await asyncio.sleep(0.01)

        allowed1, req1 = await req_task
        assert allowed1 is True
        assert hub.agent.broker.verify_grant(req1.call_id, task_a, "fast_pc.screenshot", {"max_width": 1024})
        assert len(hub.agent.broker.active_scope_views()) == 1

        # Second call in the same (task_a, fast_pc) auto-approves immediately without blocking
        allowed2, req2 = await hub.agent.broker.request_and_wait(
            task_a,
            "fast_pc.paste_text",
            {"text": "print(1)"},
            scope="fast_pc",
            risk="privileged",
            timeout=0.2,
        )
        assert allowed2 is True
        assert hub.agent.broker.verify_grant(req2.call_id, task_a, "fast_pc.paste_text", {"text": "print(1)"})

        # Different scope in the same task STILL requires approval (times out here without UI decide)
        allowed_other_scope, _ = await hub.agent.broker.request_and_wait(
            task_a,
            "mcp.browser.click",
            {},
            scope="mcp_tool",
            risk="privileged",
            timeout=0.08,
        )
        assert allowed_other_scope is False

        # Different task in the same scope STILL requires approval
        allowed_other_task, _ = await hub.agent.broker.request_and_wait(
            task_b,
            "fast_pc.screenshot",
            {"max_width": 1024},
            scope="fast_pc",
            risk="read_only",
            timeout=0.08,
        )
        assert allowed_other_task is False

        # Revoking task_a immediately revokes auto-approval
        hub.agent.broker.revoke_task_scopes(task_a)
        assert hub.agent.broker.active_scope_views() == []
        allowed_after_revoke, _ = await hub.agent.broker.request_and_wait(
            task_a,
            "fast_pc.screenshot",
            {"max_width": 1024},
            scope="fast_pc",
            risk="read_only",
            timeout=0.08,
        )
        assert allowed_after_revoke is False

    asyncio.run(_run())
    store.close()


def test_fast_pc_wait_paste_and_screenshot_tools(tmp_path: Path) -> None:
    store = Store(tmp_path / "vision_gui.db")
    store.update_settings({"pc_control_enabled": True, "pet_blindfold": False})
    hub = Hub(store)

    async def _noop_broadcast(*_args: Any, **_kw: Any) -> None:
        return None

    hub.broadcast = _noop_broadcast  # type: ignore[method-assign]

    # Verify TOOL_DECLARATIONS exposes all 3 new tools
    names = {d["name"] for d in TOOL_DECLARATIONS}
    assert {"paste_text", "wait", "screenshot"} <= names

    # Verify PcController._do_paste_text forwards submit_keys
    ctrl = PcController()
    called: list[tuple[str, Any]] = []
    with (
        patch.object(ctrl, "paste_text", side_effect=lambda t, replace_all=False, press_enter=False: called.append(("paste", t)) or f"pasted {len(t)} chars"),
        patch.object(ctrl, "_do_press_keys", side_effect=lambda k: called.append(("keys", k)) or f"pressed {k}"),
    ):
        paste_out = ctrl._do_paste_text("print('hi')", replace_all=True, submit_keys="shift+enter")
    assert "shift+enter" in paste_out
    assert called == [("paste", "print('hi')"), ("keys", "shift+enter")]

    async def _run() -> None:
        # 1. pc_wait executes cleanly without needing approval and responds to cancel
        wait_res = await hub.agent.fast_pc.execute_tool("wait", {"seconds": 0.5})
        assert wait_res == {"allowed": True, "text": "waited 0.5s"}

        cancel_ev = asyncio.Event()
        cancel_ev.set()
        stopped_wait = await hub.agent.fast_pc.execute_tool("wait", {"seconds": 5.0}, cancel=cancel_ev)
        assert stopped_wait["allowed"] is False

        # 2. pc_screenshot obeys blindfold immediately
        store.update_settings({"pet_blindfold": True})
        bf_shot = await hub.agent.fast_pc.execute_tool("screenshot", {"max_width": 1024})
        assert bf_shot["allowed"] is False

        # 3. pc_screenshot captures under single-use grant and returns image_data_url
        store.update_settings({"pet_blindfold": False})
        tid = store.create_agent_task("chat", "Inspect Kaggle notebook")
        with patch.object(
            fast_pc_mod,
            "capture_scoped_screenshot",
            side_effect=lambda task_id, broker, blindfolded, max_width=1024: {
                "task_id": task_id,
                "width": 1024,
                "height": 576,
                "bytes": 4321,
                "mime": "image/jpeg",
                "data_base64": "AQID",
            },
        ):
            shot_task = asyncio.create_task(hub.agent.fast_pc.execute_tool("screenshot", {"max_width": 1024}, task_id=tid))
            for _ in range(50):
                pending = hub.agent.broker.pending_views()
                if pending:
                    await hub.agent.broker.decide(pending[0]["call_id"], True)
                    break
                await asyncio.sleep(0.01)
            shot_res = await shot_task

        assert shot_res["allowed"] is True
        assert shot_res["image_data_url"] == "data:image/jpeg;base64,AQID"
        assert hub.agent.broker.consume_task_vision(tid) is False

    asyncio.run(_run())
    store.close()


def test_multistep_loop_prunes_old_screenshots_and_revokes_scope(tmp_path: Path) -> None:
    store = Store(tmp_path / "loop_vision.db")
    cid = store.save_character(normalize_card({"name": "Phoebe"}), b"")
    store.update_settings(
        {
            "active_character_id": cid,
            "model": "openai/gpt-4o",
            "pc_control_enabled": True,
            "agent_max_steps": 12,
        }
    )
    hub = Hub(store)

    async def _noop_broadcast(*_args: Any, **_kw: Any) -> None:
        return None

    hub.broadcast = _noop_broadcast  # type: ignore[method-assign]
    chat_id = hub.ensure_chat(cid)
    store.add_message(chat_id, "user", "Check the Kaggle cell output twice and finish.")

    seen_wires: list[list[dict[str, Any]]] = []
    call_counter = 0

    async def _fake_stream(_cfg: Any, wire: list[dict[str, Any]], _cancel: Any, tools: Any = None) -> Any:
        nonlocal call_counter
        seen_wires.append(json.loads(json.dumps(wire)))
        call_counter += 1
        if call_counter == 1:
            yield {
                "type": "tool_calls",
                "calls": [{"id": "c1", "name": "pc_screenshot", "arguments": '{"max_width": 800}'}],
            }
        elif call_counter == 2:
            yield {
                "type": "tool_calls",
                "calls": [{"id": "c2", "name": "pc_screenshot", "arguments": '{"max_width": 800}'}],
            }
        else:
            yield {"type": "text", "delta": "Finished multi-step visual check!"}

    async def _approver() -> None:
        for _ in range(100):
            pending = hub.agent.broker.pending_views()
            if pending:
                # Approve with 10m task scope so step 2 runs automatically
                await hub.agent.broker.decide(pending[0]["call_id"], True, grant_scope_sec=600)
                return
            await asyncio.sleep(0.01)

    shot_num = 0

    def _fake_capture(task_id: str, _broker: Any, blindfolded: bool, max_width: int = 1024) -> dict[str, Any]:
        nonlocal shot_num
        shot_num += 1
        return {
            "task_id": task_id,
            "width": max_width,
            "height": 600,
            "bytes": 1000 + shot_num,
            "mime": "image/jpeg",
            "data_base64": f"SHOT{shot_num}",
        }

    async def _run() -> None:
        with (
            patch("phoebe_sidecar.app.supports_tools", return_value=True),
            patch("phoebe_sidecar.app.stream_chat_events", side_effect=_fake_stream),
            patch.object(fast_pc_mod, "capture_scoped_screenshot", side_effect=_fake_capture),
        ):
            app_task = asyncio.create_task(_approver())
            await hub.generate(chat_id, hub.reserve(chat_id))
            await app_task

    asyncio.run(_run())
    assert call_counter == 3
    # Turn 3 received the pruned stub for screenshot 1 and only the latest image for screenshot 2
    turn3_obs = [
        m
        for m in seen_wires[2]
        if m.get("role") == "user"
        and (str(m.get("content")).startswith("[Previous") or isinstance(m.get("content"), list))
    ]
    assert len(turn3_obs) == 2
    assert turn3_obs[0]["content"] == "[Previous screen observation omitted to save context]"
    assert turn3_obs[1]["content"][1]["image_url"]["url"] == "data:image/jpeg;base64,SHOT2"
    # Task-scoped grant is revoked automatically once generation completes
    assert hub.agent.broker.active_scope_views() == []
    store.close()


def test_ws_complex_agent_settings_and_blindfold_revoke(tmp_path: Path) -> None:
    store = Store(tmp_path / "ws_complex.db")
    with TestClient(create_app(store, "test-token")) as client, client.websocket_connect("/ws?token=test-token") as ws:
        def send(kind: str, **payload: Any) -> None:
            ws.send_json({"v": 1, "type": kind, "id": uuid.uuid4().hex, "payload": payload})

        send("hello", client="studio")
        assert ws.receive_json()["type"] == "hello.ok"
        snap = ws.receive_json()["payload"]
        assert snap["settings"]["agent_max_steps"] == 20
        assert snap["settings"]["openclaw_timeout_sec"] == 900

        send("settings.update", patch={"agent_max_steps": 35, "openclaw_timeout_sec": 1200})
        changed = None
        for _ in range(10):
            ev = ws.receive_json()
            if ev["type"] == "settings.changed":
                changed = ev["payload"]["settings"]
                break
        assert changed is not None
        assert changed["agent_max_steps"] == 35
        assert changed["openclaw_timeout_sec"] == 1200

        send("agent.revoke_scopes")
        # Other broadcasts (e.g. companion.state after the settings change) may arrive first.
        state_ev = ws.receive_json()
        for _ in range(10):
            if state_ev["type"] == "agent.state":
                break
            state_ev = ws.receive_json()
        assert state_ev["type"] == "agent.state"
        assert state_ev["payload"]["active_scopes"] == []

    store.close()
