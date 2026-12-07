"""Native tool calling: the chat model calls approval-gated MCP tools in a loop.

End-to-end tests use real LiteLLM against a local OpenAI-compatible fixture server and a
real stdio MCP server process; only the model's decisions are scripted.
"""

from __future__ import annotations

import asyncio
import json
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from fastapi.testclient import TestClient

from phoebe_sidecar.agent.tools import build_tool_specs, parse_arguments, result_for_model, step_status
from phoebe_sidecar.app import create_app
from phoebe_sidecar.llm import LlmSettings, stream_chat_events, supports_tools
from phoebe_sidecar.store import Store

from test_milestone4 import MOCK_MCP_SERVER, hello, send, until


# ---------------------------------------------------------------------------
# Fixture model server (OpenAI chat-completions SSE)
# ---------------------------------------------------------------------------
class FakeModel:
    """Scripted model: decides per request from the conversation so far."""

    def __init__(self, tool_alias: str = "mcp_Local_Echo__echo") -> None:
        self.requests: list[dict] = []
        self.tool_alias = tool_alias

    def reply(self, body: dict) -> list[dict]:
        tool_msgs = [m for m in body.get("messages", []) if m.get("role") == "tool"]
        if body.get("tools") and not tool_msgs:
            # a tool call whose id/name and arguments arrive in separate chunks
            return [
                {"content": "[EMOTION:THINKING] Let me check."},
                {"tool_calls": [{"index": 0, "id": "call_1", "type": "function", "function": {"name": self.tool_alias, "arguments": ""}}]},
                {"tool_calls": [{"index": 0, "function": {"arguments": '{"msg": '}}]},
                {"tool_calls": [{"index": 0, "function": {"arguments": '"hi"}'}}]},
            ]
        if tool_msgs:
            return [{"content": "The tool said: " + tool_msgs[-1]["content"].splitlines()[-1]}]
        return [{"content": "plain answer"}]


def serve(model: FakeModel) -> tuple[ThreadingHTTPServer, str]:
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args) -> None:  # quiet
            pass

        def do_POST(self) -> None:  # noqa: N802
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            model.requests.append(body)
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.end_headers()
            deltas = model.reply(body)
            finish = "tool_calls" if any("tool_calls" in d for d in deltas) else "stop"
            for delta in deltas:
                frame = {"id": "x", "object": "chat.completion.chunk", "created": 1, "model": "fake", "choices": [{"index": 0, "delta": delta, "finish_reason": None}]}
                self.wfile.write(("data: " + json.dumps(frame) + "\n\n").encode())
            end = {"id": "x", "object": "chat.completion.chunk", "created": 1, "model": "fake", "choices": [{"index": 0, "delta": {}, "finish_reason": finish}]}
            self.wfile.write(("data: " + json.dumps(end) + "\n\n").encode())
            self.wfile.write(b"data: [DONE]\n\n")

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, f"http://127.0.0.1:{server.server_address[1]}/v1"


# ---------------------------------------------------------------------------
# Unit tests
# ---------------------------------------------------------------------------
def test_tool_specs_use_safe_unique_aliases() -> None:
    tools = [
        {"server_id": "s1", "server_name": "My Files!", "name": "read file", "qualified_name": "mcp:My Files!:read file", "description": "Read", "input_schema": {"type": "object", "properties": {"path": {"type": "string"}}}},
        {"server_id": "s2", "server_name": "My Files?", "name": "read file", "qualified_name": "mcp:My Files?:read file", "description": "", "input_schema": {}},
    ]
    specs, targets = build_tool_specs(tools)
    names = [s["function"]["name"] for s in specs]
    assert names[0] != names[1]
    assert all(len(n) <= 64 and n.replace("_", "").replace("-", "").isalnum() for n in names)
    assert targets[names[1]].server_id == "s2" and targets[names[1]].tool_name == "read file"
    assert specs[1]["function"]["parameters"] == {"type": "object", "properties": {}}


def test_argument_parsing_and_untrusted_results() -> None:
    assert parse_arguments('{"a": 1}') == ({"a": 1}, None)
    assert parse_arguments("") == ({}, None)
    assert parse_arguments("[1]")[1] is not None
    assert parse_arguments("{oops")[1] is not None
    assert "untrusted data" in result_for_model({"allowed": True, "text": "hello"})
    assert "denied" in result_for_model({"allowed": False})
    assert step_status({"allowed": False}) == "denied"
    assert step_status({"allowed": True, "is_error": True}) == "error"


def test_plain_ollama_route_is_reported_as_unsupported() -> None:
    assert supports_tools(LlmSettings(model="ollama_chat/llama3.1")) is True
    assert supports_tools(LlmSettings(model="ollama/llama3.1")) is False
    assert supports_tools(LlmSettings(model="openai/x")) is True


def test_stream_events_assemble_split_tool_calls_through_litellm() -> None:
    model = FakeModel(tool_alias="lookup")
    server, base = serve(model)
    try:
        cfg = LlmSettings(model="openai/fake", api_base=base)
        tools = [{"type": "function", "function": {"name": "lookup", "description": "", "parameters": {"type": "object", "properties": {}}}}]

        async def collect() -> list[dict]:
            return [ev async for ev in stream_chat_events(cfg, [{"role": "user", "content": "hi"}], None, tools)]

        events = asyncio.run(collect())
        assert "".join(e["delta"] for e in events if e["type"] == "text").startswith("[EMOTION:THINKING]")
        calls = next(e["calls"] for e in events if e["type"] == "tool_calls")
        assert calls == [{"id": "call_1", "name": "lookup", "arguments": '{"msg": "hi"}'}]
        assert model.requests[0]["tools"][0]["function"]["name"] == "lookup"
    finally:
        server.shutdown()


# ---------------------------------------------------------------------------
# End to end over the WebSocket protocol
# ---------------------------------------------------------------------------
def _setup(ws, base: str) -> str:
    hello(ws)
    send(ws, "settings.update", {"patch": {"model": "openai/fake", "api_base": base}})
    until(ws, "settings.changed")
    send(ws, "agent.mcp_save", {
        "name": "Local Echo", "command": sys.executable, "args": ["-u", "-c", MOCK_MCP_SERVER],
        "env": {}, "enabled": True, "require_approval": True, "timeout_sec": 10.0,
    })
    server_id = _agent_state_where(ws, lambda st: st["mcp_servers"])["mcp_servers"][0]["id"]
    send(ws, "agent.mcp_connect", {"server_id": server_id})
    _agent_state_where(ws, lambda st: st["mcp_tools"])
    return server_id


def _agent_state_where(ws, ready) -> dict:
    for _ in range(80):
        frame = ws.receive_json()
        if frame["type"] == "agent.state" and ready(frame["payload"]):
            return frame["payload"]
    raise AssertionError("agent state never became ready")


def _wait_approval(ws) -> str:
    for _ in range(80):
        frame = ws.receive_json()
        if frame["type"] == "agent.state" and frame["payload"].get("approvals"):
            return frame["payload"]["approvals"][0]["call_id"]
    raise AssertionError("no approval request")


@pytest.mark.parametrize("allow", [True, False])
def test_model_calls_mcp_tool_after_user_approval(tmp_path, allow: bool) -> None:
    model = FakeModel()
    server, base = serve(model)
    store = Store(tmp_path / "phoebe.db")
    try:
        with TestClient(create_app(store, "test-token")) as client:
            with client.websocket_connect("/ws?token=test-token") as ws:
                _setup(ws, base)
                send(ws, "chat.send", {"text": "What does the echo tool say?"})
                call_id = _wait_approval(ws)
                send(ws, "agent.approval_decide", {"call_id": call_id, "allow": allow})
                frames = until(ws, "chat.done")
                done = frames[-1]["payload"]["message"]

                tool_frames = [f["payload"]["step"] for f in frames if f["type"] == "chat.tool"]
                assert tool_frames and tool_frames[-1]["tool"] == "mcp:Local Echo:echo"
                step = done["tool_steps"][0]
                assert step["arguments"] == '{"msg": "hi"}'
                if allow:
                    assert step["status"] == "done" and step["preview"] == "echo:hi"
                    assert done["text"] == "Let me check.\n\nThe tool said: echo:hi"
                else:
                    assert step["status"] == "denied"
                    assert "denied" in done["text"]
                assert done["emotion"] == "THINKING"  # tag stripped, emotion kept

                # the model got native tools, then the result as an untrusted tool message
                first, second = model.requests[0], model.requests[1]
                assert first["tools"][0]["function"]["name"] == "mcp_Local_Echo__echo"
                assert any(m.get("identifier") is None and "Call a tool instead of claiming" in str(m.get("content")) for m in first["messages"])
                tool_msg = [m for m in second["messages"] if m["role"] == "tool"][0]
                assert tool_msg["tool_call_id"] == "call_1"
                assert ("untrusted data" in tool_msg["content"]) is allow
                assert second["messages"][-2]["tool_calls"][0]["function"]["name"] == "mcp_Local_Echo__echo"

                # persisted with the message, and an audited agent task exists
                send(ws, "chat.list", {"character_id": store.list_characters()[0]["id"]})
                tasks = [t for t in store.list_agent_tasks() if t["kind"] == "chat"]
                assert tasks and tasks[0]["status"] == "completed"
                stored = store.messages(done["chat_id"])[-1]
                assert stored.view()["tool_steps"][0]["status"] == ("done" if allow else "denied")
    finally:
        store.close()
        server.shutdown()


def test_no_tools_offered_without_connected_servers(tmp_path) -> None:
    model = FakeModel()
    server, base = serve(model)
    store = Store(tmp_path / "phoebe.db")
    try:
        with TestClient(create_app(store, "test-token")) as client:
            with client.websocket_connect("/ws?token=test-token") as ws:
                hello(ws)
                send(ws, "settings.update", {"patch": {"model": "openai/fake", "api_base": base}})
                until(ws, "settings.changed")
                send(ws, "chat.send", {"text": "hello"})
                done = until(ws, "chat.done")[-1]["payload"]["message"]
                assert done["text"] == "plain answer"
                assert "tools" not in model.requests[0]
                assert "tool_steps" not in done
    finally:
        store.close()
        server.shutdown()
