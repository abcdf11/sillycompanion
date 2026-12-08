"""Coordinator for Milestone 4 agent runtime (permissions, MCP, heartbeat, vision)."""

from __future__ import annotations

import asyncio
import logging
from typing import TYPE_CHECKING, Any

from .fast_pc import FastPcAgent
from .heartbeat import HeartbeatScheduler
from .mcp_client import McpManager
from .openclaw import OpenClawAgent
from .permissions import PermissionBroker
from .vision import capture_scoped_screenshot

if TYPE_CHECKING:
    from ..app import Hub

logger = logging.getLogger("phoebe.sidecar.agent")


class AgentRuntime:
    def __init__(self, hub: Hub) -> None:
        self.hub = hub
        self.broker = PermissionBroker(hub.store, on_change=self.publish)
        self.mcp = McpManager(hub.store, self.broker, on_change=self.publish)
        self.fast_pc = FastPcAgent(hub, self.broker)
        self.openclaw = OpenClawAgent(hub, self.broker)
        self.heartbeat = HeartbeatScheduler(hub)

    async def start(self) -> None:
        self.heartbeat.start()

    async def close(self) -> None:
        await self.heartbeat.close()
        await self.broker.cancel_all()
        await self.mcp.close_all()

    def note_user_activity(self) -> None:
        self.heartbeat.note_user_activity()

    def note_active_window(self, title: str) -> None:
        self.heartbeat.note_active_window(title)

    def view(self) -> dict[str, Any]:
        return {
            "approvals": self.broker.pending_views(),
            "active_scopes": self.broker.active_scope_views(),
            "mcp_servers": self.mcp.server_statuses(),
            "mcp_tools": self.mcp.list_tools(),
            "triggers": self.hub.store.list_heartbeat_triggers(),
            "tasks": self.hub.store.list_agent_tasks(40),
            "openclaw": self.openclaw.view(),
        }

    def cancel_openclaw(self) -> bool:
        return self.openclaw.cancel_current()

    def launch_openclaw_task(
        self,
        goal: str,
        *,
        context: str = "",
        chat_id: str | None = None,
        notify_live: bool = False,
    ) -> asyncio.Task[None]:
        async def _on_done(done_goal: str, answer: str, ok: bool) -> None:
            if notify_live and self.hub.companion.live is not None:
                status_tag = "Task result" if ok else "Task failed"
                self.hub.companion.live.send_text(
                    f"[{status_tag} for '{done_goal[:120]}']: {answer[:1200]}"
                )

        async def _runner() -> None:
            try:
                await self.openclaw.execute_task(
                    goal,
                    context=context,
                    chat_id=chat_id,
                    on_done=_on_done if notify_live else None,
                )
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                logger.exception("OpenClaw task runner failed")
                await self.hub.broadcast("error", {"message": f"OpenClaw task failed: {exc}"})

        task = asyncio.create_task(_runner())
        self.hub.tasks.add(task)
        task.add_done_callback(self.hub.tasks.discard)
        return task

    async def publish(self) -> None:
        await self.hub.broadcast("agent.state", self.view())

    def capture_once(self) -> dict[str, Any]:
        blindfolded = bool(self.hub.settings().get("pet_blindfold", False))
        task_id = self.hub.store.create_agent_task("vision", "Explicit screen capture")
        try:
            self.broker.grant_task_vision(task_id, max_captures=1, ttl_sec=30.0)
            shot = capture_scoped_screenshot(task_id, self.broker, blindfolded=blindfolded)
            self.hub.store.update_agent_task(task_id, "completed", f"Captured {shot['width']}x{shot['height']} ({shot['bytes']} B)")
            return shot
        except Exception as exc:
            self.broker.revoke_task_vision(task_id)
            self.hub.store.update_agent_task(task_id, "denied", str(exc)[:200])
            raise
        finally:
            self.broker.revoke_task_vision(task_id)
