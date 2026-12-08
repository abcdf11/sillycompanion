"""Tier 1 fast local computer-use actions for Chat and Gemini Live."""

from __future__ import annotations

import asyncio
import ctypes
import json
import sys
from typing import TYPE_CHECKING, Any

from jsonschema import validate

from ..legacy.context_watcher import get_active_window_title, is_sensitive_window
from ..legacy.pc_control import TOOL_DECLARATIONS, WINDOW_INDEPENDENT_TOOLS, PcController
from .permissions import ApprovalRequest, PermissionBroker
from .tools import ToolTarget, _schema
from .vision import capture_scoped_screenshot

if TYPE_CHECKING:
    from ..app import Hub

FAST_PC_SERVER_ID = "__fast_pc__"


def _lower_schema_types(value: Any) -> Any:
    """Convert Gemini uppercase JSON-schema type names (OBJECT/STRING/...) to lowercase."""
    if isinstance(value, list):
        return [_lower_schema_types(v) for v in value]
    if isinstance(value, dict):
        return {
            k: v.lower() if k == "type" and isinstance(v, str) else _lower_schema_types(v)
            for k, v in value.items()
        }
    return value


def build_fast_pc_tool_specs() -> tuple[list[dict[str, Any]], dict[str, ToolTarget]]:
    """Build OpenAI function-calling specs and ToolTargets for built-in fast local PC actions."""
    specs: list[dict[str, Any]] = []
    targets: dict[str, ToolTarget] = {}
    for decl in TOOL_DECLARATIONS:
        name = str(decl["name"])
        alias = f"pc_{name}"
        targets[alias] = ToolTarget(
            alias=alias,
            server_id=FAST_PC_SERVER_ID,
            tool_name=name,
            qualified_name=f"fast_pc.{name}",
        )
        desc = str(decl.get("description") or "").strip()
        specs.append(
            {
                "type": "function",
                "function": {
                    "name": alias,
                    "description": f"[fast-pc] {desc}".strip(),
                    "parameters": _schema(_lower_schema_types(decl.get("parameters"))),
                },
            }
        )
    return specs, targets


def _is_blocked_window(title: str) -> bool:
    low = (title or "").lower()
    return is_sensitive_window(title) or "phoebe" in low or "sillycompanion" in low


class FastPcAgent:
    """Executes sub-second local PC tools with PermissionBroker approvals and window guards."""

    def __init__(self, hub: Hub, broker: PermissionBroker) -> None:
        self.hub = hub
        self.broker = broker
        self._controller: PcController | None = None

    def _controller_instance(self) -> PcController:
        if self._controller is None:
            self._controller = PcController()
        return self._controller

    async def _await_approval(
        self,
        task_id: str,
        qualified: str,
        approval_args: dict[str, Any],
        *,
        scope: str,
        risk: str,
        reason: str,
        cancel: asyncio.Event | None = None,
    ) -> tuple[bool, ApprovalRequest | None]:
        approval = self.broker.request_and_wait(
            task_id,
            qualified,
            approval_args,
            scope=scope,
            risk=risk,
            reason=reason,
        )
        if cancel is None:
            return await approval
        approval_task = asyncio.create_task(approval)
        stop_task = asyncio.create_task(cancel.wait())
        try:
            done, _ = await asyncio.wait({approval_task, stop_task}, return_when=asyncio.FIRST_COMPLETED)
            if approval_task not in done:
                return False, None
            return approval_task.result()
        finally:
            for task in (approval_task, stop_task):
                if not task.done():
                    task.cancel()
            await asyncio.gather(approval_task, stop_task, return_exceptions=True)

    async def execute_tool(
        self,
        tool_name: str,
        arguments: dict[str, Any],
        *,
        task_id: str | None = None,
        cancel: asyncio.Event | None = None,
    ) -> dict[str, Any]:
        if cancel is not None and cancel.is_set():
            return {"allowed": False, "error": "Stopped by the user."}
        settings = self.hub.settings()
        if not settings.get("pc_control_enabled"):
            return {
                "allowed": True,
                "error": "Fast local PC actions are disabled. Enable them in Companion or Agent & MCP settings.",
                "is_error": True,
            }
        decl = next((tool for tool in TOOL_DECLARATIONS if tool["name"] == tool_name), None)
        if decl is None:
            return {"allowed": True, "error": f"Unknown fast PC tool '{tool_name}'.", "is_error": True}
        try:
            validate(arguments or {}, _lower_schema_types(decl["parameters"]))
        except Exception:
            return {"allowed": True, "error": "Invalid tool arguments.", "is_error": True}

        tid = task_id or self.hub.store.create_agent_task("fast_pc", f"Fast PC: {tool_name}")

        if tool_name == "wait":
            sec = max(0.5, min(30.0, float((arguments or {}).get("seconds", 3.0) or 3.0)))
            if cancel is None:
                await asyncio.sleep(sec)
            else:
                try:
                    await asyncio.wait_for(cancel.wait(), timeout=sec)
                    return {"allowed": False, "error": "Stopped by the user."}
                except asyncio.TimeoutError:
                    pass
            self.hub.store.add_agent_event(tid, "tool_executed", tool="fast_pc.wait", payload={"seconds": sec})
            return {"allowed": True, "text": f"waited {sec:.1f}s"}

        if tool_name == "screenshot":
            if settings.get("pet_blindfold"):
                return {"allowed": False, "error": "Blindfold is on; refusing screen capture."}
            max_w = max(384, min(1280, int((arguments or {}).get("max_width", 1024) or 1024)))
            shot_args = {"max_width": max_w}
            allowed, req = await self._await_approval(
                tid,
                "fast_pc.screenshot",
                shot_args,
                scope="fast_pc",
                risk="read_only",
                reason="Capture a screenshot of your primary monitor to see what is on screen.",
                cancel=cancel,
            )
            if (
                req is None
                or not allowed
                or not self.broker.verify_grant(req.call_id, tid, "fast_pc.screenshot", shot_args)
                or not self.hub.settings().get("pc_control_enabled")
                or self.hub.settings().get("pet_blindfold")
                or (cancel is not None and cancel.is_set())
            ):
                return {"allowed": False, "error": "Screenshot capture denied, expired, or stopped."}
            try:
                self.broker.grant_task_vision(tid, max_captures=1, ttl_sec=30.0)
                shot = await asyncio.to_thread(
                    capture_scoped_screenshot,
                    tid,
                    self.broker,
                    blindfolded=bool(self.hub.settings().get("pet_blindfold", False)),
                    max_width=max_w,
                )
            except Exception as exc:
                return {"allowed": True, "error": str(exc)[:300], "is_error": True}
            finally:
                self.broker.revoke_task_vision(tid)
            self.hub.store.add_agent_event(
                tid,
                "tool_executed",
                tool="fast_pc.screenshot",
                payload={"width": shot["width"], "height": shot["height"], "bytes": shot["bytes"]},
            )
            return {
                "allowed": True,
                "text": (
                    f"Captured {shot['width']}x{shot['height']} screenshot ({shot['bytes']} bytes). "
                    "Inspect the visual observation image to locate UI elements on a 0-1000 grid or read errors."
                ),
                "image_data_url": f"data:{shot['mime']};base64,{shot['data_base64']}",
                "width": shot["width"],
                "height": shot["height"],
            }

        if tool_name == "list_windows":
            if settings.get("pet_blindfold"):
                return {"allowed": False, "error": "Blindfold is on; refusing window listing."}
            if not settings.get("share_active_window"):
                allowed, req = await self._await_approval(
                    tid,
                    "fast_pc.list_windows",
                    {},
                    scope="fast_pc",
                    risk="read_only",
                    reason="List open non-sensitive desktop window titles.",
                    cancel=cancel,
                )
                if (
                    req is None
                    or not allowed
                    or not self.broker.verify_grant(req.call_id, tid, "fast_pc.list_windows", {})
                    or not self.hub.settings().get("pc_control_enabled")
                    or self.hub.settings().get("pet_blindfold")
                    or (cancel is not None and cancel.is_set())
                ):
                    return {"allowed": False, "error": "Window listing denied or expired."}
            res = await asyncio.to_thread(self._controller_instance().run, "list_windows", {})
            self.hub.store.add_agent_event(
                tid,
                "tool_executed",
                tool="fast_pc.list_windows",
                payload={"ok": bool(res.get("ok"))},
            )
            if res.get("ok"):
                return {"allowed": True, "text": str(res.get("result") or "(no visible windows)")}
            return {"allowed": True, "error": str(res.get("error") or "Failed to list windows."), "is_error": True}

        needs_fg = tool_name not in WINDOW_INDEPENDENT_TOOLS
        if (needs_fg or tool_name in ("media_control", "focus_window")) and sys.platform != "win32":
            return {"allowed": True, "error": f"{tool_name} is only supported on Windows.", "is_error": True}

        target_hwnd: Any = None
        target_title = ""
        user32: Any = None
        if needs_fg:
            user32 = ctypes.windll.user32
            user32.GetForegroundWindow.restype = ctypes.c_void_p
            user32.SetForegroundWindow.argtypes = [ctypes.c_void_p]
            target_hwnd = user32.GetForegroundWindow()
            target_title = get_active_window_title()
            if _is_blocked_window(target_title):
                return {
                    "allowed": True,
                    "error": "The target is a sensitive window or SillyCompanion itself; action refused.",
                    "is_error": True,
                }

        clean_args = json.loads(json.dumps(arguments or {}))
        approval_args: dict[str, Any] = {"parameters": clean_args}
        if target_title:
            approval_args["target_window"] = target_title[:200]

        qualified = f"fast_pc.{tool_name}"
        allowed, req = await self._await_approval(
            tid,
            qualified,
            approval_args,
            scope="fast_pc",
            risk="privileged",
            reason=f"Fast local PC action: {tool_name}",
            cancel=cancel,
        )
        if (
            req is None
            or not allowed
            or not self.broker.verify_grant(req.call_id, tid, qualified, approval_args)
            or not self.hub.settings().get("pc_control_enabled")
            or (cancel is not None and cancel.is_set())
        ):
            return {"allowed": False, "error": f"Fast PC action '{tool_name}' denied, expired, or disabled."}

        if needs_fg and user32 is not None and target_hwnd is not None:
            user32.SetForegroundWindow(target_hwnd)
            await asyncio.sleep(0.15)
            if user32.GetForegroundWindow() != target_hwnd:
                return {
                    "allowed": True,
                    "error": "Cannot restore the approved target window; action cancelled.",
                    "is_error": True,
                }

        res = await asyncio.to_thread(self._controller_instance().run, tool_name, clean_args)
        self.hub.store.add_agent_event(
            tid,
            "tool_executed",
            tool=qualified,
            payload={"arguments": clean_args, "ok": bool(res.get("ok"))},
        )
        if res.get("ok"):
            return {"allowed": True, "text": str(res.get("result") or "done")}
        return {"allowed": True, "error": str(res.get("error") or "Fast PC action failed."), "is_error": True}


__all__ = ["FAST_PC_SERVER_ID", "FastPcAgent", "build_fast_pc_tool_specs"]
