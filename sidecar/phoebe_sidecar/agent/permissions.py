"""Scoped one-time permission broker and task vision grants."""

from __future__ import annotations

import asyncio
import copy
import hashlib
import json
import time
import uuid
from dataclasses import dataclass
from typing import Any, Awaitable, Callable

from ..store import Store


def canonical_args_hash(tool: str, arguments: dict[str, Any]) -> str:
    """Deterministic SHA-256 over tool name and canonical JSON arguments."""
    payload = json.dumps(
        {"tool": tool, "arguments": arguments or {}},
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        default=str,
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class ApprovalRequest:
    call_id: str
    task_id: str
    tool: str
    arguments: dict[str, Any]
    args_hash: str
    scope: str
    risk: str
    reason: str
    created_at: float
    expires_at: float

    def view(self) -> dict[str, Any]:
        return {
            "call_id": self.call_id,
            "task_id": self.task_id,
            "tool": self.tool,
            "arguments": copy.deepcopy(self.arguments),
            "args_hash": self.args_hash,
            "scope": self.scope,
            "risk": self.risk,
            "reason": self.reason,
            "created_at": self.created_at,
            "expires_at": self.expires_at,
        }


class PermissionBroker:
    """Issues immutable, hash-bound, one-time approvals and task-scoped vision grants."""

    def __init__(self, store: Store, on_change: Callable[[], Awaitable[None]] | None = None) -> None:
        self.store = store
        self._on_change = on_change
        self._pending: dict[str, tuple[ApprovalRequest, asyncio.Future[bool]]] = {}
        self._grants: dict[str, dict[str, Any]] = {}
        self._vision_grants: dict[str, dict[str, Any]] = {}
        self._scope_grants: dict[tuple[str, str], dict[str, Any]] = {}

    def pending_views(self) -> list[dict[str, Any]]:
        now = time.time()
        return [req.view() for req, _ in self._pending.values() if req.expires_at > now]

    def active_scope_views(self) -> list[dict[str, Any]]:
        now = time.time()
        expired = [k for k, v in self._scope_grants.items() if float(v.get("expires_at", 0.0)) <= now]
        for k in expired:
            self._scope_grants.pop(k, None)
        return sorted(
            (dict(v) for v in self._scope_grants.values()),
            key=lambda item: (str(item.get("task_id", "")), str(item.get("scope", ""))),
        )

    def grant_task_scope(self, task_id: str, scope: str, ttl_sec: float = 600.0) -> dict[str, Any]:
        clean_task = str(task_id or "").strip()
        clean_scope = str(scope or "").strip()
        clamped_ttl = max(10.0, min(1800.0, float(ttl_sec)))
        grant = {
            "task_id": clean_task,
            "scope": clean_scope,
            "expires_at": time.time() + clamped_ttl,
        }
        if clean_task and clean_scope:
            self._scope_grants[(clean_task, clean_scope)] = grant
            self.store.add_agent_event(
                clean_task,
                "scope_granted",
                tool=clean_scope,
                payload={"scope": clean_scope, "ttl_sec": clamped_ttl, "expires_at": grant["expires_at"]},
            )
        return grant

    def has_scope_grant(self, task_id: str, scope: str) -> bool:
        key = (str(task_id or "").strip(), str(scope or "").strip())
        grant = self._scope_grants.get(key)
        if grant is None:
            return False
        if time.time() > float(grant.get("expires_at", 0.0)):
            self._scope_grants.pop(key, None)
            return False
        return True

    def revoke_task_scopes(self, task_id: str) -> None:
        clean_task = str(task_id or "").strip()
        for key in [k for k in self._scope_grants if k[0] == clean_task]:
            self._scope_grants.pop(key, None)

    def revoke_all_scopes(self) -> None:
        self._scope_grants.clear()

    async def _notify(self) -> None:
        if self._on_change is not None:
            await self._on_change()

    async def request_and_wait(
        self,
        task_id: str,
        tool: str,
        arguments: dict[str, Any],
        scope: str = "tool_call",
        risk: str = "privileged",
        reason: str = "",
        timeout: float = 60.0,
    ) -> tuple[bool, ApprovalRequest]:
        now = time.time()
        call_id = uuid.uuid4().hex
        frozen_args = copy.deepcopy(arguments or {})
        args_hash = canonical_args_hash(tool, frozen_args)
        req = ApprovalRequest(
            call_id=call_id,
            task_id=task_id,
            tool=tool,
            arguments=frozen_args,
            args_hash=args_hash,
            scope=scope,
            risk=risk,
            reason=reason,
            created_at=now,
            expires_at=now + max(1.0, float(timeout)),
        )
        self.store.add_agent_event(
            task_id,
            "proposal",
            tool=tool,
            payload={"call_id": call_id, "args_hash": args_hash, "arguments": frozen_args, "scope": scope, "risk": risk},
        )
        if self.has_scope_grant(task_id, scope):
            self.store.add_agent_event(
                task_id,
                "approval_decided",
                tool=tool,
                payload={"call_id": call_id, "allowed": True, "scope_grant": True, "scope": scope},
            )
            self._grants[call_id] = {
                "task_id": task_id,
                "args_hash": args_hash,
                "expires_at": time.time() + 120.0,
            }
            return True, req

        self.store.add_agent_event(
            task_id,
            "approval_requested",
            tool=tool,
            payload={"call_id": call_id, "expires_at": req.expires_at, "reason": reason},
        )

        loop = asyncio.get_running_loop()
        fut: asyncio.Future[bool] = loop.create_future()
        self._pending[call_id] = (req, fut)

        allowed = False
        try:
            await self._notify()
            allowed = bool(await asyncio.wait_for(fut, timeout=max(0.05, float(timeout))))
        except asyncio.TimeoutError:
            self.store.add_agent_event(task_id, "tool_denied", tool=tool, payload={"call_id": call_id, "reason": "timeout"})
            allowed = False
        finally:
            self._pending.pop(call_id, None)
            await self._notify()

        if allowed:
            self._grants[call_id] = {
                "task_id": task_id,
                "args_hash": args_hash,
                "expires_at": time.time() + 120.0,
            }
        return allowed, req

    async def decide(self, call_id: str, allow: bool, grant_scope_sec: float = 0.0) -> bool:
        entry = self._pending.get(call_id)
        if entry is None:
            return False
        req, fut = entry
        if time.time() > req.expires_at:
            if not fut.done():
                fut.set_result(False)
            self.store.add_agent_event(req.task_id, "tool_denied", tool=req.tool, payload={"call_id": call_id, "reason": "expired"})
            return False
        granted_scope = 0.0
        if allow and float(grant_scope_sec or 0.0) > 0:
            granted_scope = max(10.0, min(1800.0, float(grant_scope_sec)))
            self.grant_task_scope(req.task_id, req.scope, ttl_sec=granted_scope)
        self.store.add_agent_event(
            req.task_id,
            "approval_decided",
            tool=req.tool,
            payload={
                "call_id": call_id,
                "allowed": bool(allow),
                "grant_scope_sec": granted_scope,
                "scope": req.scope,
            },
        )
        if not allow:
            self.store.add_agent_event(req.task_id, "tool_denied", tool=req.tool, payload={"call_id": call_id, "reason": "denied"})
        if not fut.done():
            fut.set_result(bool(allow))
        return True

    def verify_grant(self, call_id: str, task_id: str, tool: str, arguments: dict[str, Any]) -> bool:
        """Consume and validate a single-use approval grant against task and argument hash."""
        grant = self._grants.pop(call_id, None)
        if grant is None:
            return False
        if time.time() > float(grant["expires_at"]):
            return False
        if grant["task_id"] != task_id:
            return False
        return grant["args_hash"] == canonical_args_hash(tool, arguments or {})

    # -- Task-scoped screen vision grants -------------------------------
    def grant_task_vision(self, task_id: str, max_captures: int = 1, ttl_sec: float = 60.0) -> None:
        self._vision_grants[task_id] = {
            "remaining": max(1, int(max_captures)),
            "expires_at": time.time() + max(5.0, float(ttl_sec)),
        }
        self.store.update_agent_task(task_id, "running", vision_granted=True)

    def consume_task_vision(self, task_id: str) -> bool:
        grant = self._vision_grants.get(task_id)
        if grant is None:
            return False
        if time.time() > float(grant["expires_at"]) or int(grant["remaining"]) <= 0:
            self._vision_grants.pop(task_id, None)
            self.store.update_agent_task(task_id, "running", vision_granted=False)
            return False
        grant["remaining"] = int(grant["remaining"]) - 1
        if grant["remaining"] <= 0:
            self._vision_grants.pop(task_id, None)
            self.store.update_agent_task(task_id, "running", vision_granted=False)
        return True

    def revoke_task_vision(self, task_id: str) -> None:
        if self._vision_grants.pop(task_id, None) is not None:
            self.store.update_agent_task(task_id, "running", vision_granted=False)

    def revoke_all_vision(self) -> None:
        for tid in list(self._vision_grants):
            self.revoke_task_vision(tid)

    async def cancel_all(self) -> None:
        self.revoke_all_vision()
        self.revoke_all_scopes()
        for call_id, (req, fut) in list(self._pending.items()):
            if not fut.done():
                fut.set_result(False)
            self.store.add_agent_event(req.task_id, "tool_denied", tool=req.tool, payload={"call_id": call_id, "reason": "shutdown"})
        self._pending.clear()
        self._grants.clear()
