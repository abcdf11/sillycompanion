import asyncio
import json
import sys
import uuid
from datetime import datetime

import pytest
from fastapi.testclient import TestClient

from phoebe_sidecar.agent import MAX_TOOL_OUTPUT_CHARS, PermissionBroker, capture_scoped_screenshot, is_in_quiet_hours
from phoebe_sidecar.app import Hub, create_app
from phoebe_sidecar.store import Store

MOCK_MCP_SERVER = r"""
import json, sys, time
for raw in sys.stdin:
    line = raw.strip()
    if not line:
        continue
    msg = json.loads(line)
    mid = msg.get("id")
    method = msg.get("method")
    if method == "initialize":
        resp = {"jsonrpc": "2.0", "id": mid, "result": {"protocolVersion": "2024-11-05", "capabilities": {"tools": {}}}}
    elif method == "tools/list":
        resp = {"jsonrpc": "2.0", "id": mid, "result": {"tools": [
            {"name": "echo", "description": "Echo text", "inputSchema": {"type": "object"}},
            {"name": "slow", "description": "Slow tool", "inputSchema": {"type": "object"}},
        ]}}
    elif method == "tools/call":
        params = msg.get("params", {})
        name = params.get("name")
        args = params.get("arguments", {})
        if name == "slow":
            time.sleep(3.0)
            resp = {"jsonrpc": "2.0", "id": mid, "result": {"content": [{"type": "text", "text": "done"}]}}
        elif args.get("big"):
            resp = {"jsonrpc": "2.0", "id": mid, "result": {"content": [{"type": "text", "text": "X" * 20000}]}}
        else:
            resp = {"jsonrpc": "2.0", "id": mid, "result": {"content": [{"type": "text", "text": f"echo:{args.get('msg', '')}"}]}}
    else:
        continue
    sys.stdout.write(json.dumps(resp) + "\n")
    sys.stdout.flush()
"""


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
    for _ in range(50):
        f = ws.receive_json()
        frames.append(f)
        if f["type"] == type_:
            return frames
    raise AssertionError(f"Missing {type_}: {frames}")


def test_permission_broker_grants_timeout_and_vision(tmp_path):
    async def run():
        store = Store(tmp_path / "phoebe.db")
        try:
            broker = PermissionBroker(store)
            tid = store.create_agent_task("mcp", "Broker test")

            # Timeout executes nothing and logs denial
            allowed, _req = await broker.request_and_wait(tid, "mcp:test:write", {"x": 1}, timeout=0.06)
            assert allowed is False
            events = store.list_agent_events(tid)
            assert [e["kind"] for e in events] == ["proposal", "approval_requested", "tool_denied"]

            # Approve once, reject tampered args, allow exact match once, reject replay
            task = asyncio.create_task(broker.request_and_wait(tid, "mcp:test:write", {"x": 2}, timeout=2.0))
            await asyncio.sleep(0.02)
            pending = broker.pending_views()
            assert len(pending) == 1
            cid = pending[0]["call_id"]
            assert await broker.decide(cid, True) is True
            allowed2, req2 = await task
            assert allowed2 is True
            assert broker.verify_grant(req2.call_id, "wrong-task", "mcp:test:write", {"x": 2}) is False
            # verify_grant consumes grant on attempt
            task2 = asyncio.create_task(broker.request_and_wait(tid, "mcp:test:write", {"x": 3}, timeout=2.0))
            await asyncio.sleep(0.02)
            cid2 = broker.pending_views()[0]["call_id"]
            await broker.decide(cid2, True)
            allowed3, req3 = await task2
            assert allowed3 is True
            assert broker.verify_grant(req3.call_id, tid, "mcp:test:write", {"x": 3}) is True
            assert broker.verify_grant(req3.call_id, tid, "mcp:test:write", {"x": 3}) is False

            # Scoped vision: blindfold blocks; grant allows once then revokes
            broker.grant_task_vision(tid, max_captures=1)
            with pytest.raises(PermissionError):
                capture_scoped_screenshot(tid, broker, blindfolded=True)
            assert broker.consume_task_vision(tid) is False

            broker.grant_task_vision(tid, max_captures=1)
            assert broker.consume_task_vision(tid) is True
            assert broker.consume_task_vision(tid) is False
        finally:
            store.close()

    asyncio.run(run())


def test_mcp_stdio_session_approval_cap_and_timeout(tmp_path):
    async def run():
        store = Store(tmp_path / "phoebe.db")
        hub = Hub(store)
        try:
            sid = store.save_mcp_server(
                "Mock",
                sys.executable,
                args=["-u", "-c", MOCK_MCP_SERVER],
                require_approval=True,
                timeout_sec=1.0,
            )
            await hub.agent.mcp.connect(sid)
            tools = hub.agent.mcp.list_tools()
            assert {t["name"] for t in tools} == {"echo", "slow"}

            # Denied call executes nothing
            call_deny = asyncio.create_task(hub.agent.mcp.execute_tool(sid, "echo", {"msg": "nope"}))
            await asyncio.sleep(0.05)
            cid = hub.agent.broker.pending_views()[0]["call_id"]
            await hub.agent.broker.decide(cid, False)
            res_deny = await call_deny
            assert res_deny["allowed"] is False

            # Approved huge output is capped at MAX_TOOL_OUTPUT_CHARS and marked untrusted
            call_big = asyncio.create_task(hub.agent.mcp.execute_tool(sid, "echo", {"big": True}))
            await asyncio.sleep(0.05)
            cid2 = hub.agent.broker.pending_views()[0]["call_id"]
            await hub.agent.broker.decide(cid2, True)
            res_big = await call_big
            assert res_big["allowed"] is True
            assert res_big["truncated"] is True
            assert res_big["untrusted_tool_output"] is True
            assert res_big["text"].startswith("X" * MAX_TOOL_OUTPUT_CHARS)

            # Timeout cancels slow tool cleanly
            call_slow = asyncio.create_task(hub.agent.mcp.execute_tool(sid, "slow", {}))
            await asyncio.sleep(0.05)
            cid3 = hub.agent.broker.pending_views()[0]["call_id"]
            await hub.agent.broker.decide(cid3, True)
            res_slow = await call_slow
            assert res_slow["is_error"] is True
        finally:
            await hub.agent.close()
            store.close()

    asyncio.run(run())


def test_heartbeat_quiet_hours_and_trigger_execution(tmp_path):
    assert is_in_quiet_hours(23, 23, 8) is True
    assert is_in_quiet_hours(2, 23, 8) is True
    assert is_in_quiet_hours(12, 23, 8) is False
    assert is_in_quiet_hours(10, 9, 17) is True
    assert is_in_quiet_hours(10, 10, 10) is False

    async def run():
        store = Store(tmp_path / "phoebe.db")
        hub = Hub(store)
        try:
            trig_id = store.save_heartbeat_trigger("Wave", "interval", enabled=True, interval_sec=5, cooldown_sec=60, action="animate")
            # Off by default -> does not fire
            assert await hub.agent.heartbeat.evaluate_once(datetime(2026, 1, 1, 12, 0)) == []

            store.update_settings({"heartbeat_enabled": True, "heartbeat_quiet_start": 23, "heartbeat_quiet_end": 8})
            # Quiet hours -> does not fire
            assert await hub.agent.heartbeat.evaluate_once(datetime(2026, 1, 1, 2, 0)) == []
            # Daytime -> fires once, then cooldown blocks immediate re-fire
            assert await hub.agent.heartbeat.evaluate_once(datetime(2026, 1, 1, 12, 0)) == [trig_id]
            assert await hub.agent.heartbeat.evaluate_once(datetime(2026, 1, 1, 12, 0)) == []

            # Blindfold suppresses
            store.update_settings({"pet_blindfold": True})
            hub.agent.heartbeat._last_fired.clear()
            assert await hub.agent.heartbeat.evaluate_once(datetime(2026, 1, 1, 12, 0)) == []
        finally:
            store.close()

    asyncio.run(run())


def test_ws_agent_mcp_triggers_audit_and_redaction(tmp_path):
    store = Store(tmp_path / "phoebe.db")
    try:
        with TestClient(create_app(store, "test-token")) as client:
            with client.websocket_connect("/ws?token=test-token") as ws:
                snap = hello(ws)
                assert snap["settings"]["heartbeat_enabled"] is False

                send(
                    ws,
                    "agent.mcp_save",
                    {
                        "name": "Local Echo",
                        "command": sys.executable,
                        "args": ["-u", "-c", MOCK_MCP_SERVER],
                        "env": {"SECRET_KEY": "super-secret-token"},
                        "enabled": True,
                        "require_approval": True,
                        "timeout_sec": 10.0,
                    },
                )
                state = until(ws, "agent.state")[-1]["payload"]
                srv = state["mcp_servers"][0]
                assert srv["env"] == {"SECRET_KEY": "[redacted]"}
                assert "super-secret-token" not in json.dumps(state)

                send(ws, "agent.mcp_connect", {"server_id": srv["id"]})
                connected = until(ws, "agent.state")[-1]["payload"]
                assert connected["mcp_tools"][0]["name"] == "echo"

                # Call tool -> approval appears -> approve -> result + durable audit trail
                send(ws, "agent.mcp_call", {"server_id": srv["id"], "tool_name": "echo", "arguments": {"msg": "hi"}})
                st_wait = until(ws, "agent.state")[-1]["payload"]
                approval = st_wait["approvals"][0]
                send(ws, "agent.approval_decide", {"call_id": approval["call_id"], "allow": True})
                res_frames = until(ws, "agent.mcp_result")
                mcp_res = res_frames[-1]["payload"]
                assert mcp_res["text"] == "echo:hi"

                send(ws, "agent.task_events", {"task_id": mcp_res["task_id"]})
                events = until(ws, "agent.task_events")[-1]["payload"]["events"]
                kinds = [e["kind"] for e in events]
                assert kinds == ["proposal", "approval_requested", "approval_decided", "tool_executed"]

                # Trigger create & manual run
                send(ws, "agent.trigger_save", {"name": "Check", "kind": "idle", "enabled": True, "interval_sec": 60, "cooldown_sec": 60, "match_pattern": "", "action": "silent", "prompt": ""})
                st_trig = until(ws, "agent.state")[-1]["payload"]
                tid = st_trig["triggers"][0]["id"]
                send(ws, "agent.trigger_run", {"trigger_id": tid})
                st_after = until(ws, "agent.state")[-1]["payload"]
                assert any(t["kind"] == "heartbeat" and t["status"] == "completed" for t in st_after["tasks"])

                send(ws, "agent.mcp_disconnect", {"server_id": srv["id"]})
                until(ws, "agent.state")
    finally:
        store.close()
