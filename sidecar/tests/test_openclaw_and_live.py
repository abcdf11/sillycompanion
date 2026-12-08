import asyncio
import json
import threading
import uuid
from http.server import BaseHTTPRequestHandler, HTTPServer

from fastapi.testclient import TestClient

from phoebe_sidecar.app import Hub, create_app, seed_default_character
from phoebe_sidecar.llm import LlmSettings, request_preview
from phoebe_sidecar.store import Store


def _start_mock_openclaw():
    calls: list[dict] = []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path == "/v1/models":
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(json.dumps({"object": "list", "data": [{"id": "openclaw/default"}]}).encode())
                return
            self.send_response(404)
            self.end_headers()

        def do_POST(self):
            if self.path == "/v1/chat/completions":
                length = int(self.headers.get("Content-Length", "0"))
                body = json.loads(self.rfile.read(length).decode("utf-8"))
                calls.append({"auth": self.headers.get("Authorization"), "body": body})
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(
                    json.dumps(
                        {"choices": [{"message": {"role": "assistant", "content": "Checked Desktop: 2 notes."}}]}
                    ).encode()
                )
                return
            self.send_response(404)
            self.end_headers()

        def log_message(self, format, *args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    url = f"http://127.0.0.1:{server.server_address[1]}"
    return server, url, calls


def test_openclaw_timeout_and_token_redaction(tmp_path):
    store = Store(tmp_path / "phoebe.db")
    seed_default_character(store)
    store.update_settings({"openclaw_token": "secret-oc-token"})
    hub = Hub(store)
    pub = hub.public_settings()
    assert pub["openclaw_token"] is True
    assert hub.agent.openclaw.view()["has_token"] is True
    assert hub.agent.openclaw.view()["url"] == "http://127.0.0.1:18800"

    oc_preview = request_preview(LlmSettings(model="openai/openclaw/default"), [{"role": "user", "content": "hi"}])
    normal_preview = request_preview(LlmSettings(model="ollama/llama3.1"), [{"role": "user", "content": "hi"}])
    assert oc_preview["timeout"] == 900  # default openclaw_timeout_sec
    assert normal_preview["timeout"] == 90


def test_openclaw_disabled_refuses_and_approval_gates_execution(tmp_path, monkeypatch):
    server, url, calls = _start_mock_openclaw()
    try:
        store = Store(tmp_path / "phoebe.db")
        seed_default_character(store)
        hub = Hub(store)

        async def noop_broadcast(*_args, **_kwargs):
            return None

        monkeypatch.setattr(hub, "broadcast", noop_broadcast)

        async def run():
            res_disabled = await hub.agent.openclaw.execute_task("List files")
            assert res_disabled["ok"] is False
            assert "enable openclaw" in res_disabled["error"].lower()
            assert calls == []

            store.update_settings(
                {
                    "openclaw_enabled": True,
                    "openclaw_url": url,
                    "openclaw_token": "tok-123",
                    "openclaw_require_approval": True,
                }
            )
            health = await hub.agent.openclaw.check_health()
            assert health["reachable"] is True
            assert health["error"] is None

            # 1) Denied -> gateway never called
            async def deny_when_requested():
                while not hub.agent.broker.pending_views():
                    await asyncio.sleep(0.01)
                call_id = hub.agent.broker.pending_views()[0]["call_id"]
                await hub.agent.broker.decide(call_id, False)

            denier = asyncio.create_task(deny_when_requested())
            res_denied = await hub.agent.openclaw.execute_task("Delete Desktop")
            await denier
            assert res_denied["ok"] is False
            assert "denied" in res_denied["error"].lower()
            assert calls == []

            # 2) Approved -> gateway called once + durable events saved
            async def approve_when_requested():
                while not hub.agent.broker.pending_views():
                    await asyncio.sleep(0.01)
                call_id = hub.agent.broker.pending_views()[0]["call_id"]
                await hub.agent.broker.decide(call_id, True)

            approver = asyncio.create_task(approve_when_requested())
            cid = hub.active_character_id()
            assert cid is not None
            chat_id = hub.ensure_chat(cid)
            res_ok = await hub.agent.openclaw.execute_task("Check Desktop notes", chat_id=chat_id)
            await approver
            assert res_ok["ok"] is True
            assert res_ok["untrusted_tool_output"] is True
            assert res_ok["output"] == "Checked Desktop: 2 notes."
            assert len(calls) == 1
            assert calls[0]["auth"] == "Bearer tok-123"
            assert any(
                m.role == "assistant" and "[OpenClaw] Checked Desktop: 2 notes." in m.text
                for m in store.messages(chat_id)
            )
            events = store.list_agent_events(res_ok["task_id"])
            kinds = [e["kind"] for e in events]
            assert "proposal" in kinds and "approval_decided" in kinds and "tool_executed" in kinds and "tool_result" in kinds

        asyncio.run(run())
    finally:
        server.shutdown()
        server.server_close()


def test_ws_agent_slash_command_delegates_to_openclaw(tmp_path):
    server, url, calls = _start_mock_openclaw()
    try:
        store = Store(tmp_path / "phoebe.db")
        store.update_settings(
            {
                "openclaw_enabled": True,
                "openclaw_url": url,
                "openclaw_token": "ws-tok",
                "openclaw_require_approval": False,
            }
        )
        app = create_app(store, "test-token")
        with TestClient(app) as client:
            with client.websocket_connect("/ws?token=test-token") as ws:
                ws.send_json({"v": 1, "type": "hello", "id": uuid.uuid4().hex, "payload": {"client": "studio", "version": "0.1.0"}})
                assert ws.receive_json()["type"] == "hello.ok"
                snap = ws.receive_json()
                assert snap["type"] == "state.snapshot"
                assert "gemini-2.5-flash" in snap["payload"]["settings"]["live_model"]
                assert snap["payload"]["agent"]["openclaw"]["enabled"] is True

                chat_id = snap["payload"]["active_chat"]["id"]
                ws.send_json({"v": 1, "type": "chat.send", "id": uuid.uuid4().hex, "payload": {"chat_id": chat_id, "text": "/agent inspect desktop"}})

                seen_openclaw = False
                for _ in range(12):
                    ev = ws.receive_json()
                    if ev["type"] == "chat.message" and "[OpenClaw] Checked Desktop: 2 notes." in ev["payload"]["message"]["text"]:
                        seen_openclaw = True
                        break
                assert seen_openclaw
                assert len(calls) == 1
                assert calls[0]["auth"] == "Bearer ws-tok"
    finally:
        server.shutdown()
        server.server_close()


def _isolate_openclaw_token_files(tmp_path, monkeypatch) -> None:
    """Hide real `.openclaw_token` files (workspace root, cwd) from discovery in tests."""
    import phoebe_sidecar.agent.openclaw as openclaw_mod

    fake_pkg = tmp_path / "ws" / "studio" / "sidecar" / "phoebe_sidecar" / "agent"
    fake_pkg.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(openclaw_mod, "__file__", str(fake_pkg / "openclaw.py"))
    monkeypatch.chdir(tmp_path)


def test_openclaw_autodiscovers_token_from_home_config(tmp_path, monkeypatch):
    fake_home = tmp_path / "home"
    cfg_dir = fake_home / ".openclaw-phoebe"
    cfg_dir.mkdir(parents=True)
    (cfg_dir / "openclaw.json").write_text(
        json.dumps({"gateway": {"auth": {"token": "auto-home-token"}}}),
        encoding="utf-8",
    )
    monkeypatch.setenv("HOME", str(fake_home))
    monkeypatch.setenv("USERPROFILE", str(fake_home))
    monkeypatch.delenv("PHOEBE_LEGACY_ROOT", raising=False)
    monkeypatch.delenv("OPENCLAW_TOKEN", raising=False)
    monkeypatch.delenv("OPENCLAW_GATEWAY_TOKEN", raising=False)
    _isolate_openclaw_token_files(tmp_path, monkeypatch)

    store = Store(tmp_path / "phoebe.db")
    seed_default_character(store)
    hub = Hub(store)
    assert hub.agent.openclaw._resolve_token() == "auto-home-token"

    store.update_settings({"openclaw_token": "explicit-ui-token"})
    assert hub.agent.openclaw._resolve_token() == "explicit-ui-token"


def test_openclaw_port_match_and_chat_brain_autofill(tmp_path, monkeypatch):
    fake_home = tmp_path / "home"
    (fake_home / ".openclaw").mkdir(parents=True)
    (fake_home / ".openclaw" / "openclaw.json").write_text(
        json.dumps({"gateway": {"port": 19999, "auth": {"token": "wrong-port-token"}}}),
        encoding="utf-8",
    )
    (fake_home / ".openclaw-custom").mkdir(parents=True)
    (fake_home / ".openclaw-custom" / "openclaw.json").write_text(
        json.dumps({"gateway": {"port": 18800, "auth": {"token": "matched-port-token"}}}),
        encoding="utf-8",
    )
    monkeypatch.setenv("HOME", str(fake_home))
    monkeypatch.setenv("USERPROFILE", str(fake_home))
    monkeypatch.delenv("PHOEBE_LEGACY_ROOT", raising=False)
    monkeypatch.delenv("OPENCLAW_TOKEN", raising=False)
    monkeypatch.delenv("OPENCLAW_GATEWAY_TOKEN", raising=False)
    _isolate_openclaw_token_files(tmp_path, monkeypatch)

    server, url, calls = _start_mock_openclaw()
    try:
        # Rewrite the custom profile to match the dynamic test server port
        port = int(url.rsplit(":", 1)[-1])
        (fake_home / ".openclaw-custom" / "openclaw.json").write_text(
            json.dumps({"gateway": {"port": port, "auth": {"token": "matched-port-token"}}}),
            encoding="utf-8",
        )
        store = Store(tmp_path / "phoebe.db")
        seed_default_character(store)
        store.update_settings(
            {
                "model": "openai/openclaw/default",
                "api_base": f"{url}/v1",
                "api_key": "",
                "openclaw_url": url,
                "openclaw_token": "",
                "agent_tool_instructions": False,
                "voice_enabled": False,
            }
        )
        hub = Hub(store)
        assert hub.agent.openclaw._resolve_token() == "matched-port-token"

        seen_kwargs: dict = {}

        async def fake_stream(cfg, _wire, _cancel):
            seen_kwargs["api_key"] = cfg.api_key
            yield "Done!"

        monkeypatch.setattr("phoebe_sidecar.app.stream_chat", fake_stream)
        cid = hub.active_character_id()
        assert cid is not None
        chat_id = hub.ensure_chat(cid)
        store.add_message(chat_id, "user", "hi")
        asyncio.run(hub.generate(chat_id, hub.reserve(chat_id)))
        assert seen_kwargs.get("api_key") == "matched-port-token"
    finally:
        server.shutdown()
        server.server_close()


def test_live_auto_start_and_continuous_settings_defaults_off(tmp_path):
    store = Store(tmp_path / "phoebe.db")
    seed_default_character(store)
    hub = Hub(store)
    pub = hub.public_settings()
    assert pub["live_auto_start"] is False
    assert pub["live_continuous_screen"] is False
    assert pub["live_continuous_pc_audio"] is False


def test_live_tool_handler_passes_context_and_notifies_live(tmp_path, monkeypatch):
    store = Store(tmp_path / "phoebe.db")
    seed_default_character(store)
    store.update_settings({"openclaw_enabled": True, "openclaw_require_approval": False})
    hub = Hub(store)
    hub.active_window = "Visual Studio Code"
    hub.companion.subtitle = "Help me fix app.py"

    captured: dict = {}

    def fake_launch(goal, *, context="", chat_id=None, notify_live=False):
        captured["goal"] = goal
        captured["context"] = context
        captured["chat_id"] = chat_id
        captured["notify_live"] = notify_live
        return None

    class DummyLoop:
        def call_soon_threadsafe(self, fn):
            fn()

    hub.companion.loop = DummyLoop()
    hub.companion.live_chat = "chat_123"
    monkeypatch.setattr(hub.agent, "launch_openclaw_task", fake_launch)

    res = hub.agent.openclaw.live_tool_handler("do_task", {"goal": "Check pytest errors"})
    assert res["ok"] is True
    assert captured["goal"] == "Check pytest errors"
    assert "Visual Studio Code" in captured["context"]
    assert "Help me fix app.py" in captured["context"]
    assert captured["chat_id"] == "chat_123"
    assert captured["notify_live"] is True
