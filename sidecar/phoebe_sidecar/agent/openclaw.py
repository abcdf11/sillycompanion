"""Modular OpenClaw gateway client for approval-gated computer agent tasks."""

from __future__ import annotations

import asyncio
import json
import logging
import os
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from pathlib import Path
from typing import TYPE_CHECKING, Any, Awaitable, Callable

from .mcp_client import MAX_TOOL_OUTPUT_CHARS
from .permissions import PermissionBroker

if TYPE_CHECKING:
    from ..app import Hub

logger = logging.getLogger("phoebe.sidecar.openclaw")

DEFAULT_OPENCLAW_URL = "http://127.0.0.1:18800"
DEFAULT_OPENCLAW_MODEL = "openclaw/default"

OPENCLAW_LIVE_TOOLS: list[dict[str, Any]] = [
    {
        "name": "do_task",
        "description": (
            "Hand a LARGE, multi-step autonomous task to OpenClaw (coding, debugging, shell, files, deep research, "
            "multi-page browser workflows). Prefer fast local PC tools (open_url, open_app, media_control, "
            "focus_window, click, type_text, press_keys, scroll) for quick 1-2 step actions when available. "
            "Requires one-time UI approval if configured; returns at once and reports later as a [Task result] note."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "goal": {"type": "STRING", "description": "Clear, complete multi-step computer-use goal to execute."},
            },
            "required": ["goal"],
        },
    },
    {
        "name": "task_status",
        "description": "Check whether OpenClaw is currently working on a computer task and elapsed time.",
        "parameters": {"type": "OBJECT", "properties": {}},
    },
]


def _extract_gateway_token(raw: dict[str, Any]) -> tuple[str, int | None]:
    gw = raw.get("gateway") if isinstance(raw.get("gateway"), dict) else {}
    auth = gw.get("auth") if isinstance(gw.get("auth"), dict) else {}
    tok = str(auth.get("token") or gw.get("token") or raw.get("token") or "").strip()
    port_val = gw.get("port")
    port = int(port_val) if isinstance(port_val, int) and port_val > 0 else None
    return tok, port


def discover_openclaw_token(
    settings: dict[str, Any],
    data_dir: Path | None = None,
    url: str = "",
) -> str:
    """Resolve the OpenClaw gateway bearer token from settings, env, token files, or local profiles."""
    tok = str(settings.get("openclaw_token") or "").strip()
    if tok:
        return tok
    for env_key in ("OPENCLAW_TOKEN", "OPENCLAW_GATEWAY_TOKEN"):
        env_tok = os.environ.get(env_key, "").strip()
        if env_tok:
            return env_tok

    token_files: list[Path] = []
    legacy_root = os.environ.get("PHOEBE_LEGACY_ROOT", "").strip()
    if legacy_root:
        token_files.append(Path(legacy_root) / ".openclaw_token")
    if data_dir is not None:
        token_files.append(Path(data_dir) / ".openclaw_token")
    here = Path(__file__).resolve()
    for anc_idx in (3, 4):
        if anc_idx < len(here.parents):
            cand = here.parents[anc_idx] / ".openclaw_token"
            if cand not in token_files:
                token_files.append(cand)
    cwd_tok = Path.cwd() / ".openclaw_token"
    if cwd_tok not in token_files:
        token_files.append(cwd_tok)
    for token_file in token_files:
        try:
            if token_file.is_file():
                val = token_file.read_text(encoding="utf-8").strip()
                if val:
                    return val
        except OSError:
            pass

    target_url = (url or str(settings.get("openclaw_url") or DEFAULT_OPENCLAW_URL)).strip()
    target_port = urllib.parse.urlparse(target_url).port or 18800

    home = Path.home()
    cfg_candidates: list[Path] = [
        home / ".openclaw-phoebe" / "openclaw.json",
        home / ".openclaw" / "openclaw.json",
    ]
    try:
        for extra in sorted(home.glob(".openclaw-*/openclaw.json")):
            if extra not in cfg_candidates:
                cfg_candidates.append(extra)
    except OSError:
        pass

    fallback_tok = ""
    for cfg_path in cfg_candidates:
        try:
            if not cfg_path.is_file():
                continue
            raw = json.loads(cfg_path.read_text(encoding="utf-8"))
            if not isinstance(raw, dict):
                continue
            gw_tok, gw_port = _extract_gateway_token(raw)
            if not gw_tok:
                continue
            if gw_port == target_port:
                return gw_tok
            if not fallback_tok:
                fallback_tok = gw_tok
        except (OSError, ValueError, TypeError):
            pass
    return fallback_tok


class OpenClawAgent:
    """Bridges SillyCompanion to a local OpenClaw gateway with PermissionBroker approval."""

    def __init__(self, hub: Hub, broker: PermissionBroker) -> None:
        self.hub = hub
        self.broker = broker
        self._session = f"sillycompanion-{uuid.uuid4().hex[:8]}"
        self._running_task: tuple[str, float] | None = None
        self._cancel_event: asyncio.Event | None = None
        self._reachable = False
        self._last_error: str | None = None
        self._last_result: dict[str, Any] | None = None
        self._lock = asyncio.Lock()

    def cancel_current(self) -> bool:
        if self._cancel_event is not None and not self._cancel_event.is_set():
            self._cancel_event.set()
            return True
        return False

    def _resolve_token(self) -> str:
        return discover_openclaw_token(
            self.hub.settings(),
            data_dir=self.hub.store.path.parent,
            url=str(self.hub.settings().get("openclaw_url") or DEFAULT_OPENCLAW_URL),
        )

    def _config(self) -> tuple[bool, str, str, str, bool]:
        s = self.hub.settings()
        enabled = bool(s.get("openclaw_enabled", False))
        url = (str(s.get("openclaw_url") or DEFAULT_OPENCLAW_URL).strip() or DEFAULT_OPENCLAW_URL).rstrip("/")
        model = str(s.get("openclaw_model") or DEFAULT_OPENCLAW_MODEL).strip() or DEFAULT_OPENCLAW_MODEL
        token = self._resolve_token()
        require_approval = bool(s.get("openclaw_require_approval", True))
        return enabled, url, model, token, require_approval

    @staticmethod
    def _headers(token: str) -> dict[str, str]:
        headers = {"Content-Type": "application/json"}
        if token:
            headers["Authorization"] = f"Bearer {token}"
        return headers

    @staticmethod
    def _opener() -> urllib.request.OpenerDirector:
        return urllib.request.build_opener(urllib.request.ProxyHandler({}))

    @staticmethod
    def _redact(text: str, token: str) -> str:
        if token and text:
            return text.replace(token, "[redacted]")
        return text

    def view(self) -> dict[str, Any]:
        enabled, url, model, token, require_approval = self._config()
        running = self._running_task
        return {
            "enabled": enabled,
            "url": url,
            "model": model,
            "has_token": bool(token),
            "require_approval": require_approval,
            "reachable": self._reachable,
            "running": running is not None,
            "current_goal": running[0] if running else "",
            "elapsed_sec": round(time.monotonic() - running[1], 1) if running else 0.0,
            "error": self._last_error,
            "last_result": self._last_result,
        }

    def _http_error_message(self, exc: urllib.error.HTTPError, token: str) -> str:
        if exc.code == 401:
            return (
                "OpenClaw HTTP 401 Unauthorized — paste your OpenClaw gateway token into "
                "Agent & MCP → OpenClaw → Gateway token (from .openclaw_token or ~/.openclaw-phoebe/openclaw.json)."
            )
        try:
            detail = json.loads(exc.read().decode("utf-8")).get("error", {}).get("message", "")
        except Exception:
            detail = str(exc)
        if exc.code == 403:
            hint = (
                "OpenClaw HTTP 403 Forbidden — check that gateway.http.endpoints.chatCompletions.enabled "
                "and token scopes/permissions are allowed in ~/.openclaw-phoebe/openclaw.json"
            )
            return self._redact(f"{hint} ({detail})" if detail else hint, token)
        return self._redact(f"OpenClaw HTTP error: {detail or exc}", token)

    async def check_health(self) -> dict[str, Any]:
        _, url, _, token, _ = self._config()

        def _probe() -> tuple[bool, str | None]:
            try:
                req = urllib.request.Request(f"{url}/v1/models", headers=self._headers(token))
                with self._opener().open(req, timeout=3) as resp:
                    if resp.status == 200:
                        return True, None
                    return False, f"Gateway returned HTTP {resp.status}"
            except urllib.error.HTTPError as exc:
                return False, self._http_error_message(exc, token)[:300]
            except Exception as exc:
                return False, self._redact(str(exc), token)[:300]

        ok, err = await asyncio.to_thread(_probe)
        self._reachable = ok
        self._last_error = err
        return self.view()

    async def execute_task(
        self,
        goal: str,
        *,
        context: str = "",
        chat_id: str | None = None,
        on_done: Callable[[str, str, bool], Awaitable[None]] | None = None,
    ) -> dict[str, Any]:
        enabled, url, model, token, require_approval = self._config()
        clean_goal = (goal or "").strip()[:4000]
        if not enabled:
            return {"ok": False, "error": "Enable OpenClaw computer agent in Agent & MCP settings first."}
        if not clean_goal:
            return {"ok": False, "error": "OpenClaw goal must not be empty."}
        if self._running_task is not None or self._lock.locked():
            cur = self._running_task[0] if self._running_task else "another task"
            return {"ok": False, "error": f"OpenClaw is already working on: {cur}"}

        async with self._lock:
            task_id = self.hub.store.create_agent_task("openclaw", f"OpenClaw: {clean_goal[:72]}")
            args = {"goal": clean_goal, "url": url, "model": model}
            if require_approval:
                await self.hub.agent.publish()
                allowed, req = await self.broker.request_and_wait(
                    task_id,
                    "openclaw.do_task",
                    args,
                    scope="openclaw_agent",
                    risk="privileged",
                    reason="OpenClaw can use your browser, shell, and files to complete this task.",
                )
                if not allowed or not self.broker.verify_grant(req.call_id, task_id, "openclaw.do_task", args):
                    self.hub.store.update_agent_task(task_id, "denied", "Denied or expired")
                    await self.hub.agent.publish()
                    if on_done is not None:
                        await on_done(clean_goal, "OpenClaw task denied or timed out.", False)
                    return {"ok": False, "task_id": task_id, "error": "OpenClaw task denied or timed out."}

            self._running_task = (clean_goal, time.monotonic())
            self._last_error = None
            self.hub.store.add_agent_event(
                task_id,
                "tool_executed",
                tool="openclaw.do_task",
                payload={"goal": clean_goal, "url": url, "model": model},
            )
            self.hub.store.update_agent_task(task_id, "running", f"Running: {clean_goal[:120]}")
            await self.hub.agent.publish()

            prompt_text = clean_goal
            if context.strip():
                prompt_text += f"\n\nContext from SillyCompanion:\n{context.strip()}"
            prompt_text += (
                "\n\nWork autonomously until the goal is done. Finish with a concise plain-text "
                "summary of what you did and the outcome (no markdown)."
            )

            body = json.dumps(
                {
                    "model": model,
                    "user": self._session,
                    "messages": [{"role": "user", "content": prompt_text}],
                }
            ).encode("utf-8")

            timeout_sec = max(60, min(3600, int(self.hub.settings().get("openclaw_timeout_sec") or 900)))

            def _call_gateway() -> tuple[bool, str]:
                try:
                    req = urllib.request.Request(
                        f"{url}/v1/chat/completions",
                        data=body,
                        headers=self._headers(token),
                        method="POST",
                    )
                    with self._opener().open(req, timeout=timeout_sec) as resp:
                        data = json.loads(resp.read().decode("utf-8"))
                    content = (data.get("choices") or [{}])[0].get("message", {}).get("content") or ""
                    text = str(content).strip()
                    if not text:
                        return False, "OpenClaw finished without returning text."
                    return True, text
                except urllib.error.HTTPError as exc:
                    return False, self._http_error_message(exc, token)
                except Exception as exc:
                    return False, self._redact(f"OpenClaw request failed: {exc}", token)

            cancel_ev = asyncio.Event()
            self._cancel_event = cancel_ev
            gateway_task = asyncio.ensure_future(asyncio.to_thread(_call_gateway))
            stop_task = asyncio.ensure_future(cancel_ev.wait())
            try:
                done, _ = await asyncio.wait({gateway_task, stop_task}, return_when=asyncio.FIRST_COMPLETED)
                if gateway_task in done:
                    ok, raw_answer = gateway_task.result()
                else:
                    ok, raw_answer = False, "OpenClaw task cancelled by user."
            finally:
                if not stop_task.done():
                    stop_task.cancel()
                self._cancel_event = None
                self._running_task = None

            answer = raw_answer[:MAX_TOOL_OUTPUT_CHARS]
            self._reachable = ok or ("HTTP error" in raw_answer)
            self._last_error = None if ok else answer[:300]
            self._last_result = {
                "task_id": task_id,
                "goal": clean_goal,
                "ok": ok,
                "output": answer,
                "finished_at": time.time(),
            }
            self.hub.store.add_agent_event(
                task_id,
                "tool_result",
                tool="openclaw.do_task",
                payload={"ok": ok, "output": answer, "untrusted_tool_output": True},
            )
            self.hub.store.update_agent_task(task_id, "completed" if ok else "failed", answer[:200])
            await self.hub.agent.publish()

            if chat_id and self.hub.store.chat_character(chat_id) is not None:
                prefix = "[OpenClaw]" if ok else "[OpenClaw failed]"
                msg = self.hub.store.add_message(chat_id, "assistant", f"{prefix} {answer}")
                await self.hub.broadcast("chat.message", {"chat_id": chat_id, "message": msg.view()})
                if ok:
                    await self.hub.companion.on_reply(answer)

            if on_done is not None:
                await on_done(clean_goal, answer, ok)

            return {
                "ok": ok,
                "task_id": task_id,
                "goal": clean_goal,
                "output": answer,
                "untrusted_tool_output": True,
            }

    def live_tool_handler(self, name: str, arguments: dict[str, Any]) -> dict[str, Any] | None:
        if name == "task_status":
            cur = self._running_task
            if cur is None:
                return {"ok": True, "status": "idle - no OpenClaw task running"}
            return {"ok": True, "status": f"working on: {cur[0]}", "seconds": int(time.monotonic() - cur[1])}
        if name != "do_task":
            return None
        enabled, _, _, _, require_approval = self._config()
        if not enabled:
            return {"ok": False, "error": "OpenClaw computer agent is disabled in Agent & MCP settings."}
        goal = str(arguments.get("goal") or "").strip()[:4000]
        if not goal:
            return {"ok": False, "error": "Empty goal."}
        if self._running_task is not None or self._lock.locked():
            cur = self._running_task[0] if self._running_task else "another task"
            return {"ok": False, "error": f"Already working on: {cur}. Wait for it to finish."}
        loop = self.hub.companion.loop
        if loop is None:
            return {"ok": False, "error": "Sidecar event loop unavailable."}
        chat_id = self.hub.companion.live_chat
        ctx_parts: list[str] = []
        if self.hub.active_window:
            ctx_parts.append(f"Active window: {self.hub.active_window}")
        if self.hub.companion.subtitle:
            ctx_parts.append(f"Live context: {self.hub.companion.subtitle[:400]}")
        ctx_note = "\n".join(ctx_parts)
        loop.call_soon_threadsafe(
            lambda: self.hub.agent.launch_openclaw_task(goal, context=ctx_note, chat_id=chat_id, notify_live=True)
        )
        note = "waiting for UI approval" if require_approval else "running now"
        return {
            "ok": True,
            "result": f"OpenClaw task submitted ({note}). Keep chatting; you'll get a [Task result] note when it's done.",
        }
