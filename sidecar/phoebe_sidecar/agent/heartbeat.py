"""Asynchronous heartbeat scheduler (disabled by default; respects quiet hours)."""

from __future__ import annotations

import asyncio
import logging
import time
from datetime import datetime
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from ..app import Hub

logger = logging.getLogger("phoebe.sidecar.heartbeat")


def is_in_quiet_hours(hour: int, start: int, end: int) -> bool:
    """Return True when ``hour`` (0..23) falls inside [start, end) quiet window."""
    if start == end:
        return False
    if start < end:
        return start <= hour < end
    return hour >= start or hour < end


class HeartbeatScheduler:
    """Evaluates user-configured interval, idle, and app-change triggers without busy polling."""

    def __init__(self, hub: Hub, tick_sec: float = 5.0) -> None:
        self.hub = hub
        self.tick_sec = tick_sec
        self._task: asyncio.Task[None] | None = None
        self._closed = False
        self.last_user_activity = time.monotonic()
        self.last_app_title = ""
        self._pending_app_change = False
        self._last_fired: dict[str, float] = {}
        self._last_dedup: dict[str, str] = {}

    def start(self) -> None:
        if self._task is None:
            self._task = asyncio.create_task(self._loop())

    async def close(self) -> None:
        self._closed = True
        if self._task is not None:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
            self._task = None

    def note_user_activity(self) -> None:
        self.last_user_activity = time.monotonic()

    def note_active_window(self, title: str) -> None:
        clean = (title or "").strip()
        if clean and clean != self.last_app_title:
            self.last_app_title = clean
            self._pending_app_change = True

    async def _loop(self) -> None:
        while not self._closed:
            await asyncio.sleep(self.tick_sec)
            try:
                await self.evaluate_once()
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception("Heartbeat evaluation tick failed")

    async def evaluate_once(self, now_dt: datetime | None = None) -> list[str]:
        s = self.hub.settings()
        if not s.get("heartbeat_enabled", False):
            self._pending_app_change = False
            return []
        if s.get("pet_blindfold", False) or self.hub.generations:
            return []

        current_dt = now_dt or datetime.now()
        if is_in_quiet_hours(
            current_dt.hour,
            int(s.get("heartbeat_quiet_start", 23)),
            int(s.get("heartbeat_quiet_end", 8)),
        ):
            return []

        now_mono = time.monotonic()
        fired_ids: list[str] = []
        triggers = self.hub.store.list_heartbeat_triggers()
        app_changed = self._pending_app_change
        self._pending_app_change = False

        for trig in triggers:
            if not trig.get("enabled"):
                continue
            tid = trig["id"]
            cooldown = max(5.0, float(trig.get("cooldown_sec") or 120))
            last_at = self._last_fired.get(tid, 0.0)
            if (now_mono - last_at) < cooldown:
                continue

            kind = trig.get("kind")
            interval = max(5.0, float(trig.get("interval_sec") or 300))
            should_fire = False
            dedup_key = ""

            if kind == "interval":
                if (now_mono - last_at) >= interval:
                    should_fire = True
            elif kind == "idle":
                if (now_mono - self.last_user_activity) >= interval:
                    should_fire = True
            elif kind == "app_change":
                if app_changed and self.last_app_title:
                    pat = str(trig.get("match_pattern") or "").strip().lower()
                    if not pat or pat in self.last_app_title.lower():
                        dedup_key = self.last_app_title.lower()
                        if self._last_dedup.get(tid) != dedup_key:
                            should_fire = True

            if should_fire:
                self._last_fired[tid] = now_mono
                if dedup_key:
                    self._last_dedup[tid] = dedup_key
                await self.fire_trigger(trig)
                fired_ids.append(tid)

        return fired_ids

    async def fire_trigger(self, trig: dict[str, Any]) -> str:
        task_id = self.hub.store.create_agent_task("heartbeat", f"Trigger: {trig['name']}")
        action = trig.get("action", "animate")
        self.hub.store.add_agent_event(
            task_id,
            "heartbeat_fired",
            tool=f"heartbeat.{action}",
            payload={"trigger_id": trig["id"], "kind": trig["kind"], "action": action},
        )
        s = self.hub.settings()
        if action == "animate":
            await self.hub.broadcast("avatar.emotion", {"emotion": "HAPPY"})
            await self.hub.broadcast("avatar.action", {"action": "WAVE"})
            self.hub.store.update_agent_task(task_id, "completed", "Animated companion")
        elif action == "chat" and s.get("heartbeat_allow_chat", False):
            cid = self.hub.active_character_id()
            if cid:
                chat_id = self.hub.ensure_chat(cid)
                prompt = str(trig.get("prompt") or "Say a brief friendly check-in.").strip()
                if chat_id in self.hub.generations:
                    self.hub.store.update_agent_task(task_id, "skipped", "A reply is already being written")
                else:
                    # a one-off cue: the companion speaks first; no user message is created
                    cancel = self.hub.reserve(chat_id)
                    self.hub.launch(chat_id, cancel, cue=f"Heartbeat '{trig['name']}': {prompt}")
                    self.hub.store.update_agent_task(task_id, "completed", "Initiated proactive chat")
            else:
                self.hub.store.update_agent_task(task_id, "skipped", "No active character")
        else:
            self.hub.store.update_agent_task(task_id, "completed", "Silent check completed")
        await self.hub.agent.publish()
        return task_id
