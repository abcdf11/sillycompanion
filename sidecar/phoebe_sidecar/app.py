"""FastAPI application: WebSocket hub + small REST surface.

All windows connect to ``/ws?token=…``. The sidecar owns the state and broadcasts every
change to every connected window, which keeps the pet overlay and the studio in sync.
"""

from __future__ import annotations

import asyncio
import base64
import copy
import json
import logging
import re
import secrets
from contextlib import asynccontextmanager
from datetime import datetime
from pathlib import Path
from typing import Any, Awaitable, Callable

from fastapi import FastAPI, HTTPException, Query, WebSocket, WebSocketDisconnect
from fastapi.responses import Response
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, ValidationError

from . import __version__
from .agent import AgentRuntime
from .avatars import BUILTIN_PACK_ID, AvatarPackError, AvatarPackStore
from .cards import CardError, normalize_card, parse_card_bytes, safe_filename, to_v2, write_png_card
from .llm import LlmSettings, friendly_error, request_preview, stream_chat, stream_chat_events, supports_tools
from .lorebook import ScanContext, evaluate_lorebooks, normalize_book_entries
from .prompt import (
    DEFAULT_PROMPT_BLOCKS,
    PromptContext,
    PromptMessage,
    PromptSettings,
    assemble_prompt,
    estimate_tokens,
    substitute_macros,
)
from .protocol import (
    PROTOCOL_VERSION,
    AgentMcpCall,
    AgentMcpRef,
    AgentMcpSave,
    AgentOpenClawRun,
    AgentTaskRef,
    AgentTriggerRef,
    AgentTriggerSave,
    AgentVisionCapture,
    AvatarPackRef,
    AvatarPackSave,
    CharacterExport,
    CharacterImport,
    CharacterRef,
    CharacterUpdate,
    ChatBranch,
    ChatDeleteChat,
    ChatEdit,
    ChatImportJsonl,
    ChatList,
    ChatNew,
    ChatOnly,
    ChatOpen,
    ChatRef,
    ChatRegenerate,
    ChatRename,
    ChatSend,
    ChatSwipe,
    Hello,
    LorebookRef,
    LorebookSave,
    SettingsUpdate,
    Envelope,
    CompanionControl,
    ApprovalDecision,
    make,
)
from .macro_vars import MacroVariables
from .agent.tools import TOOL_USE_GUIDANCE, build_tool_specs, parse_arguments, result_for_model, step_status
from .store import Message, Store
from .companion import CompanionRuntime
from .tags import TagStream

logger = logging.getLogger("phoebe.sidecar")

ASSETS = Path(__file__).resolve().parent / "assets"
ALLOWED_ORIGINS = ["tauri://localhost", "http://tauri.localhost", "https://tauri.localhost", "http://127.0.0.1:1420", "http://localhost:1420"]
MAX_FRAME_BYTES = 48 * 1024 * 1024

DEFAULT_SETTINGS: dict[str, Any] = {
    "user_name": "User",
    "persona_description": "",
    "active_character_id": None,
    # LLM (LiteLLM)
    "model": "lm_studio/google/gemma-4-e4b",
    "api_base": "http://127.0.0.1:1234/v1",
    "api_key": "",
    "temperature": 0.9,
    "top_p": 1.0,
    "max_tokens": 400,
    "min_p": 0.0,
    "top_k": 0,
    "repetition_penalty": 1.0,
    "frequency_penalty": 0.0,
    "presence_penalty": 0.0,
    "max_history_messages": 40,
    "context_limit": 8192,
    "prompt_blocks": copy.deepcopy(DEFAULT_PROMPT_BLOCKS),
    "authors_note": "",
    "authors_note_depth": 4,
    "authors_note_role": "system",
    "lorebook_scan_depth": 4,
    "lorebook_budget_tokens": 1024,
    "lorebook_recursive": True,
    "lorebook_case_sensitive": False,
    "lorebook_match_whole_words": False,
    # prompt manager
    "main_prompt": PromptSettings().main_prompt,
    "jailbreak_prompt": "",
    "nsfw_prompt": "",
    "prefer_character_prompt": True,
    "prefer_character_jailbreak": True,
    "tag_instructions": True,
    "pet_roam": False,
    "pet_perch": False,
    "pet_idle_motion": True,
    "pet_reduced_motion": False,
    "pet_always_on_top": True,
    "pet_blindfold": False,
    "avatar_pack_id": BUILTIN_PACK_ID,
    "voice_enabled": False,
    "pc_control_enabled": False,
    "legacy_persona_enabled": True,
    "gemini_api_key": "",
    "live_model": "gemini-2.5-flash-native-audio-preview-12-2025",
    "live_voice": "Leda",
    "heartbeat_enabled": False,
    "heartbeat_quiet_start": 23,
    "heartbeat_quiet_end": 8,
    "heartbeat_allow_chat": False,
    "agent_tool_instructions": True,
    "openclaw_enabled": False,
    "openclaw_url": "http://127.0.0.1:18800",
    "openclaw_token": "",
    "openclaw_model": "openclaw/default",
    "openclaw_require_approval": True,
}
SECRET_KEYS = {"api_key", "gemini_api_key", "openclaw_token"}
GLOBAL_VARIABLES_KEY = "global_variables"
MAX_TOOL_STEPS = 6  # model turns that may call tools before it must answer in text


class Hub:
    def __init__(self, store: Store) -> None:
        self.store = store
        self.avatars = AvatarPackStore(store.path.parent / "avatars")
        self.clients: set[WebSocket] = set()
        self.generations: dict[str, asyncio.Event] = {}
        self.tasks: set[asyncio.Task[None]] = set()
        self.last_prompt: dict[str, dict[str, Any]] = {}
        self.live_messages: dict[str, dict[str, Any]] = {}
        self.active_window = ""
        self.companion = CompanionRuntime(self)
        self.agent = AgentRuntime(self)

    # -- plumbing -------------------------------------------------------
    async def send(self, ws: WebSocket, frame: dict[str, Any]) -> None:
        try:
            await ws.send_text(json.dumps(frame, ensure_ascii=False))
        except Exception:
            self.clients.discard(ws)

    async def broadcast(self, type_: str, payload: dict[str, Any], re: str | None = None) -> None:
        frame = make(type_, payload, re)
        for ws in list(self.clients):
            await self.send(ws, frame)

    # -- state ----------------------------------------------------------
    def settings(self) -> dict[str, Any]:
        return self.store.get_settings(DEFAULT_SETTINGS)

    def public_settings(self) -> dict[str, Any]:
        s = self.settings()
        s.pop(GLOBAL_VARIABLES_KEY, None)  # macro state, not a UI setting
        for k in SECRET_KEYS:
            s[k] = bool(s.get(k))  # never send secrets to the UI, only whether one is set
        return s

    def active_character_id(self) -> str | None:
        cid = self.settings().get("active_character_id")
        if cid and self.store.get_character(cid):
            return cid
        chars = self.store.list_characters()
        return chars[0]["id"] if chars else None

    def chat_view(self, chat_id: str) -> dict[str, Any]:
        meta = self.store.get_chat(chat_id) or {}
        return {
            "id": chat_id,
            "character_id": meta.get("character_id") or self.store.chat_character(chat_id),
            "title": meta.get("title", ""),
            "parent_chat_id": meta.get("parent_chat_id"),
            "branch_message_id": meta.get("branch_message_id"),
            "branch_swipe_index": meta.get("branch_swipe_index"),
            "messages": [self.live_messages.get(m.id, m.view()) for m in self.store.messages(chat_id)],
        }

    def ensure_chat(self, character_id: str) -> str:
        chat_id = self.store.latest_chat(character_id)
        if chat_id:
            return chat_id
        return self.new_chat(character_id)

    def new_chat(self, character_id: str) -> str:
        found = self.store.get_character(character_id)
        if found is None:
            raise KeyError("character not found")
        card = found[0]
        name = card["data"]["name"]
        chat_id = self.store.create_chat(character_id, f"{name} - {datetime.now():%Y-%m-%d @%Hh %Mm %Ss}")
        first = card["data"].get("first_mes", "")
        if first.strip():
            ctx = self.prompt_context(card, chat_id, self.load_variables(chat_id))
            from .prompt import substitute_macros
            from .tags import strip_tags

            text, emotion, actions = strip_tags(substitute_macros(first, ctx))
            self.store.add_message(chat_id, "assistant", text, {"emotion": emotion, "actions": actions})
            # alternate greetings become swipes of the first message, like SillyTavern
            msgs = self.store.messages(chat_id)
            for alt in card["data"].get("alternate_greetings", []):
                atext, aemo, aact = strip_tags(substitute_macros(alt, ctx))
                self.store.set_swipe(msgs[0].id, len(self.store.get_message(msgs[0].id).swipes), atext, {"emotion": aemo, "actions": aact})
            self.store.select_swipe(msgs[0].id, 0)
            self.save_variables(chat_id, ctx.variables)  # type: ignore[arg-type]
        return chat_id

    def snapshot(self) -> dict[str, Any]:
        cid = self.active_character_id()
        chat = None
        if cid:
            chat = self.chat_view(self.ensure_chat(cid))
        return {
            "settings": self.public_settings(),
            "characters": self.store.list_characters(),
            "active_character_id": cid,
            "active_chat": chat,
            "chats": self.store.list_chats(cid) if cid else [],
            "lorebooks": self.store.list_lorebooks(),
            "avatar_packs": self.avatars.list_packs(),
            "agent": self.agent.view(),
            "generating_chat_ids": list(self.generations),
            "companion": self.companion.view(),
        }

    def load_variables(self, chat_id: str) -> MacroVariables:
        """SillyTavern local (chat_metadata.variables) + global variables for one pass."""
        meta = self.store.get_chat_meta(chat_id) if chat_id else {}
        return MacroVariables.from_state(meta.get("variables"), self.settings().get(GLOBAL_VARIABLES_KEY))

    def save_variables(self, chat_id: str, variables: MacroVariables) -> None:
        if variables.local_dirty and chat_id:
            meta = self.store.get_chat_meta(chat_id)
            meta["variables"] = variables.local
            self.store.set_chat_meta(chat_id, meta)
        if variables.global_dirty:
            self.store.update_settings({GLOBAL_VARIABLES_KEY: variables.global_})
        variables.local_dirty = variables.global_dirty = False

    def prompt_context(
        self, card: dict[str, Any], chat_id: str = "", variables: MacroVariables | None = None
    ) -> PromptContext:
        s = self.settings()
        d = card["data"]
        return PromptContext(
            chat_id=chat_id,
            variables=variables,
            char=d["name"],
            user=s.get("user_name") or "User",
            description=d.get("description", ""),
            personality=d.get("personality", ""),
            scenario=d.get("scenario", ""),
            persona=s.get("persona_description", ""),
            mes_example=d.get("mes_example", ""),
            card_system_prompt=d.get("system_prompt", ""),
            card_post_history=d.get("post_history_instructions", ""),
            depth_prompt=d.get("extensions", {}).get("depth_prompt", {}),
            active_window=self.active_window,
        )

    # -- generation -----------------------------------------------------
    def reserve(self, chat_id: str) -> asyncio.Event:
        if self.store.chat_character(chat_id) is None:
            raise KeyError("Chat not found.")
        if chat_id in self.generations:
            raise ValueError("Already generating a reply. Stop it before modifying this chat.")
        cancel = asyncio.Event()
        self.generations[chat_id] = cancel
        return cancel

    def launch(self, chat_id: str, cancel: asyncio.Event, target: Message | None = None) -> None:
        async def run() -> None:
            try:
                await self.generate(chat_id, cancel, target)
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception("Generation task failed")
                await self.broadcast("chat.error", {"chat_id": chat_id, "message": "Generation failed. Check your model settings and retry."})
            finally:
                self.generations.pop(chat_id, None)
                self.live_messages = {mid: view for mid, view in self.live_messages.items() if view["chat_id"] != chat_id}
        task = asyncio.create_task(run())
        self.tasks.add(task)
        task.add_done_callback(self.tasks.discard)

    def require_chat(self, chat_id: str, message_id: str | None = None) -> Message | None:
        if self.store.chat_character(chat_id) is None:
            raise KeyError("Chat not found.")
        if chat_id in self.generations:
            raise ValueError("Stop the reply before modifying this chat.")
        if message_id is not None:
            message = self.store.get_message(message_id)
            if message is None or message.chat_id != chat_id:
                raise KeyError("Message does not belong to this chat.")
            return message
        return None

    async def generate(self, chat_id: str, cancel: asyncio.Event, target: Message | None = None) -> None:
        """Stream a reply. With ``target`` a new swipe is added to that message instead."""
        character_id = self.store.chat_character(chat_id)
        found = self.store.get_character(character_id) if character_id else None
        if found is None:
            await self.broadcast("chat.error", {"chat_id": chat_id, "message": "Chat has no character."})
            return
        card = found[0]
        s = self.settings()
        all_msgs = self.store.messages(chat_id)
        history_msgs = [m for m in all_msgs if target is None or m.ordinal < target.ordinal]
        history_msgs = history_msgs[-int(s.get("max_history_messages") or 40) :]
        history = [{"role": m.role, "content": m.text} for m in history_msgs if m.role in ("user", "assistant")]
        pctx = self.prompt_context(card, chat_id, self.load_variables(chat_id))

        # Evaluate active global lorebooks + character embedded lorebook
        lore_entries = []
        for lb_sum in self.store.list_lorebooks():
            if not lb_sum.get("enabled"):
                continue
            lb = self.store.get_lorebook(lb_sum["id"])
            if lb is not None:
                lore_entries.extend(normalize_book_entries(lb["book"], world_name=lb["name"]))
        char_book = card.get("data", {}).get("character_book")
        if isinstance(char_book, dict):
            lore_entries.extend(normalize_book_entries(char_book, world_name=f"card:{card['data']['name']}"))

        chat_meta = self.store.get_chat_meta(chat_id)
        scan_ctx = ScanContext(
            chat_messages=[h["content"] for h in history],
            global_scan_depth=int(s.get("lorebook_scan_depth") or 4),
            budget_tokens=int(s.get("lorebook_budget_tokens") or 0),
            recursive=bool(s.get("lorebook_recursive", True)),
            case_sensitive=bool(s.get("lorebook_case_sensitive", False)),
            match_whole_words=bool(s.get("lorebook_match_whole_words", False)),
            persona_description=pctx.persona,
            char_description=pctx.description,
            char_personality=pctx.personality,
            char_depth_prompt=str((pctx.depth_prompt or {}).get("prompt", "")),
            scenario=pctx.scenario,
            creator_notes=str(card.get("data", {}).get("creator_notes", "")),
            timed_state=chat_meta.get("timed_state") if isinstance(chat_meta.get("timed_state"), dict) else {},
            macro_sub=lambda t: substitute_macros(t, pctx),
        )
        lore_result = evaluate_lorebooks(lore_entries, scan_ctx)
        if target is None and lore_entries:
            chat_meta["timed_state"] = lore_result.next_timed_state
            self.store.set_chat_meta(chat_id, chat_meta)

        ps = PromptSettings(
            main_prompt=s.get("main_prompt") or PromptSettings().main_prompt,
            jailbreak_prompt=s.get("jailbreak_prompt", ""),
            nsfw_prompt=s.get("nsfw_prompt", ""),
            prefer_character_prompt=bool(s.get("prefer_character_prompt", True)),
            prefer_character_jailbreak=bool(s.get("prefer_character_jailbreak", True)),
            tag_instructions=bool(s.get("tag_instructions", True)),
            blocks=s.get("prompt_blocks") if isinstance(s.get("prompt_blocks"), list) else None,
            authors_note=str(s.get("authors_note", "")),
            authors_note_depth=int(s.get("authors_note_depth", 4)),
            authors_note_role=str(s.get("authors_note_role", "system")),
            context_limit=int(s.get("context_limit", 0)),
            response_reserve=int(s.get("max_tokens", 400)),
        )
        assembly = assemble_prompt(pctx, history, ps, lore=lore_result)
        # persist {{setvar}}/{{incvar}}... side effects after the lorebook's own meta write
        self.save_variables(chat_id, pctx.variables)  # type: ignore[arg-type]
        prompt = list(assembly.messages)
        cfg = LlmSettings.from_settings(s)
        tool_specs: list[dict[str, Any]] = []
        tool_targets: dict[str, Any] = {}
        tool_note: str | None = None
        if s.get("agent_tool_instructions", True):
            connected = self.agent.mcp.list_tools()
            if connected and supports_tools(cfg):
                tool_specs, tool_targets = build_tool_specs(connected)
                prompt.insert(1, PromptMessage("system", TOOL_USE_GUIDANCE, "agentTools"))
            elif connected:
                tool_note = (
                    f"MCP tools are connected, but the model route '{cfg.model}' does not support tool "
                    "calling in LiteLLM, so no tools were offered (for Ollama use the ollama_chat/ prefix)."
                )
        legacy_context = self.companion.persona()
        if legacy_context:
            prompt.insert(1, PromptMessage("system", legacy_context, "legacyPersona"))
        wire: list[dict[str, Any]] = [{"role": m.role, "content": m.content} for m in prompt]
        self.last_prompt[chat_id] = {
            "chat_id": chat_id,
            "messages": [{"role": m.role, "content": m.content, "identifier": m.identifier} for m in prompt],
            "token_estimate": estimate_tokens(prompt),
            "budget": assembly.budget,
            "lorebook": lore_result.inspector_report(),
            "model": s.get("model"),
            "request": request_preview(cfg, wire, tool_specs or None),
            "tools": sorted(tool_targets),
            "tool_note": tool_note,
        }

        if target is None:
            msg = self.store.add_message(chat_id, "assistant", "", {})
            swipe_index = 0
        else:
            msg = target
            swipe_index = len(target.swipes)
            msg = self.store.set_swipe(msg.id, swipe_index, "", {})
        self.live_messages[msg.id] = msg.view()
        await self.broadcast("chat.message", {"chat_id": chat_id, "message": msg.view(), "streaming": True})

        tags = TagStream()
        stopped = False
        error: str | None = None
        last_flush = 0.0
        tool_steps: list[dict[str, Any]] = []
        agent_task: list[str] = []  # lazily created audit task id

        def meta() -> dict[str, Any]:
            out: dict[str, Any] = {"emotion": tags.emotion, "actions": list(tags.actions)}
            if tool_steps:
                out["tool_steps"] = [dict(step) for step in tool_steps]
            return out

        async def on_delta(delta: str) -> None:
            nonlocal last_flush
            visible, events = tags.feed(delta)
            self.live_messages[msg.id] = {**msg.view(), "text": tags.visible, **meta()}
            for ev in events:
                await self.broadcast(f"avatar.{ev.kind}", {ev.kind: ev.value, "chat_id": chat_id})
            if visible:
                await self.broadcast("chat.token", {"chat_id": chat_id, "message_id": msg.id, "delta": visible})
            loop_time = asyncio.get_running_loop().time()
            if loop_time - last_flush > 1.0:  # persist progress periodically
                last_flush = loop_time
                self.store.set_swipe(msg.id, swipe_index, tags.visible, meta())

        async def publish_step(step: dict[str, Any]) -> None:
            self.live_messages[msg.id] = {**msg.view(), "text": tags.visible, **meta()}
            await self.broadcast("chat.tool", {"chat_id": chat_id, "message_id": msg.id, "step": dict(step)})

        async def run_tool(call: dict[str, Any]) -> str:
            """Execute one model tool call (approval-gated) and return the tool message text."""
            target = tool_targets.get(call["name"])
            args, arg_error = parse_arguments(call.get("arguments", ""))
            step = {
                "id": call["id"],
                "tool": target.qualified_name if target else call["name"],
                "arguments": (call.get("arguments") or "{}")[:400],
                "status": "running",
                "preview": "",
            }
            tool_steps.append(step)
            await publish_step(step)
            if target is None:
                result: dict[str, Any] = {"allowed": True, "error": f"Unknown tool '{call['name']}'."}
            elif arg_error:
                result = {"allowed": True, "error": arg_error}
            else:
                if not agent_task:
                    agent_task.append(self.store.create_agent_task("chat", "Tool use while chatting"))
                    await self.agent.publish()
                job = asyncio.ensure_future(
                    self.agent.mcp.execute_tool(target.server_id, target.tool_name, args or {}, task_id=agent_task[0])
                )
                stop_wait = asyncio.ensure_future(cancel.wait())
                done, _ = await asyncio.wait({job, stop_wait}, return_when=asyncio.FIRST_COMPLETED)
                stop_wait.cancel()
                if job not in done:
                    job.cancel()
                    await asyncio.gather(job, return_exceptions=True)
                    result = {"allowed": False, "error": "Stopped by the user."}
                else:
                    try:
                        result = job.result()
                    except Exception as exc:  # disconnected server, protocol error...
                        result = {"allowed": True, "error": str(exc)[:300]}
            step["status"] = "stopped" if cancel.is_set() else step_status(result)
            step["preview"] = str(result.get("error") or result.get("text") or "")[:240]
            await publish_step(step)
            return result_for_model(result)

        async def agent_loop() -> None:
            for turn in range(MAX_TOOL_STEPS + 1):
                offer = tool_specs if turn < MAX_TOOL_STEPS else None
                calls: list[dict[str, Any]] = []
                step_text: list[str] = []
                async for ev in stream_chat_events(cfg, wire, cancel, offer):
                    if ev["type"] == "text":
                        if not step_text and turn > 0 and tags.visible:
                            await on_delta("\n\n")
                        step_text.append(ev["delta"])
                        await on_delta(ev["delta"])
                    elif ev["type"] == "tool_calls":
                        calls = ev["calls"]
                    elif ev["type"] == "usage":
                        usage = self.last_prompt[chat_id].setdefault(
                            "usage", {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0, "measured": True}
                        )
                        for key in ("prompt_tokens", "completion_tokens", "total_tokens"):
                            if isinstance(ev.get(key), int):
                                usage[key] += ev[key]
                if cancel.is_set() or not calls:
                    return
                wire.append(
                    {
                        "role": "assistant",
                        "content": "".join(step_text) or None,
                        "tool_calls": [
                            {"id": c["id"], "type": "function", "function": {"name": c["name"], "arguments": c.get("arguments") or "{}"}}
                            for c in calls
                        ],
                    }
                )
                for call in calls:
                    content = await run_tool(call)
                    wire.append({"role": "tool", "tool_call_id": call["id"], "content": content})
                    if cancel.is_set():
                        return

        try:
            if tool_specs:
                await agent_loop()
            else:
                async for delta in stream_chat(cfg, wire, cancel):
                    await on_delta(delta)
            stopped = cancel.is_set()
        except Exception as exc:  # provider / network errors
            err_text = str(exc)[:300]
            for sk in SECRET_KEYS:
                sv = s.get(sk)
                if isinstance(sv, str) and sv:
                    err_text = err_text.replace(sv, "[redacted]")
            logger.warning("Generation failed (%s): %s", type(exc).__name__, err_text)
            error = friendly_error(exc)
        tail = tags.finish()
        if tail:
            await self.broadcast("chat.token", {"chat_id": chat_id, "message_id": msg.id, "delta": tail})
        final = self.store.set_swipe(msg.id, swipe_index, tags.visible, meta())
        self.live_messages.pop(msg.id, None)
        if agent_task:
            failed = any(step["status"] == "error" for step in tool_steps)
            self.store.update_agent_task(
                agent_task[0],
                "failed" if failed else "completed",
                ", ".join(f"{step['tool']} ({step['status']})" for step in tool_steps)[:200],
            )
            await self.agent.publish()
        self.generations.pop(chat_id, None)
        if error and not tags.visible and not tool_steps:
            # nothing produced: drop the empty reply / swipe so the chat stays clean
            if target is None:
                self.store.delete_message(msg.id)
                await self.broadcast("chat.deleted", {"chat_id": chat_id, "message_id": msg.id})
            else:
                final = self._drop_swipe(msg.id, swipe_index)
                await self.broadcast("chat.message", {"chat_id": chat_id, "message": final.view()})
            await self.broadcast("chat.error", {"chat_id": chat_id, "message": error})
            return
        await self.broadcast("chat.done", {"chat_id": chat_id, "message": final.view(), "stopped": stopped})
        if error:
            await self.broadcast("chat.error", {"chat_id": chat_id, "message": error})
        elif final.text:
            await self.companion.on_reply(final.text)

    def _drop_swipe(self, message_id: str, index: int) -> Message:
        msg = self.store.get_message(message_id)
        assert msg is not None
        swipes = [s for i, s in enumerate(msg.swipes) if i != index] or [""]
        metas = [m for i, m in enumerate(msg.swipe_meta) if i != index] or [{}]
        with self.store._lock:
            self.store._db.execute(
                "UPDATE messages SET swipes=?, swipe_meta=?, swipe_id=? WHERE id=?",
                (json.dumps(swipes), json.dumps(metas), max(0, len(swipes) - 1), message_id),
            )
        return self.store.get_message(message_id)  # type: ignore[return-value]


def create_app(store: Store, token: str) -> FastAPI:
    hub = Hub(store)
    @asynccontextmanager
    async def lifespan(app: FastAPI):
        await hub.companion.start()
        await hub.agent.start()
        yield
        await hub.agent.close()
        await hub.companion.close()
        for cancel in hub.generations.values():
            cancel.set()
        tasks = list(hub.tasks)
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)

    app = FastAPI(title="SillyCompanion sidecar", version=__version__, lifespan=lifespan)
    app.add_middleware(CORSMiddleware, allow_origins=ALLOWED_ORIGINS, allow_methods=["GET"], allow_headers=[])
    app.state.hub = hub
    seed_default_character(store)

    Handler = Callable[[WebSocket, dict[str, Any], str], Awaitable[None]]
    handlers: dict[str, tuple[type[BaseModel] | None, Handler]] = {}

    def on(type_: str, model: type[BaseModel] | None = None) -> Callable[[Handler], Handler]:
        def deco(fn: Handler) -> Handler:
            handlers[type_] = (model, fn)
            return fn

        return deco

    @on("hello", Hello)
    async def _hello(ws: WebSocket, p: dict[str, Any], rid: str) -> None:
        await hub.send(ws, make("hello.ok", {"server_version": __version__, "protocol": PROTOCOL_VERSION}, rid))
        await hub.send(ws, make("state.snapshot", hub.snapshot(), rid))

    @on("chat.send", ChatSend)
    async def _send(ws: WebSocket, p: dict[str, Any], rid: str) -> None:
        chat_id = p.get("chat_id")
        if not chat_id:
            cid = hub.active_character_id()
            if cid is None:
                await hub.send(ws, make("error", {"message": "Import a character first."}, rid))
                return
            chat_id = hub.ensure_chat(cid)
        text = p["text"].strip()
        if not text:
            raise ValueError("Message must contain text.")
        if text.startswith("/"):
            command, _, argument = text.partition(" ")
            if command == "/clear":
                if hub.companion.live or hub.companion.web:
                    raise ValueError("End the live call or website session before starting a new chat.")
                character_id = store.chat_character(chat_id)
                if character_id is None:
                    raise ValueError("Chat not found.")
                new_id = hub.new_chat(character_id)
                await hub.broadcast("chat.opened", {"chat": hub.chat_view(new_id)}, rid)
                return
            if command in ("/agent", "/task"):
                hub.require_chat(chat_id)
                goal = argument.strip()
                if not goal:
                    raise ValueError("Provide a task for OpenClaw, e.g. /agent check what files are on my Desktop.")
                if not hub.settings().get("openclaw_enabled", False):
                    raise ValueError("Enable OpenClaw in Agent & MCP settings before using /agent.")
                user_msg = store.add_message(chat_id, "user", text)
                await hub.broadcast("chat.message", {"chat_id": chat_id, "message": user_msg.view()}, rid)
                ctx_note = f"Active window: {hub.active_window}" if hub.active_window else ""
                hub.agent.launch_openclaw_task(goal, context=ctx_note, chat_id=chat_id)
                ack = store.add_message(chat_id, "assistant", f"Handed to OpenClaw (approve in the toast if prompted): {goal}")
                await hub.broadcast("chat.message", {"chat_id": chat_id, "message": ack.view()}, rid)
                return
            if command in ("/walk", "/emote", "/roll", "/check-screen"):
                hub.require_chat(chat_id)
                if command == "/walk":
                    store.update_settings({"pet_roam": True})
                    await hub.broadcast("settings.changed", {"settings": hub.public_settings()}, rid)
                    response = "Desktop roam is on. Give me a little room to hop."
                elif command == "/emote":
                    from .tags import EMOTIONS
                    emotion = argument.strip().upper()
                    if emotion not in EMOTIONS:
                        raise ValueError("Choose an emotion: " + ", ".join(EMOTIONS))
                    await hub.broadcast("avatar.emotion", {"emotion": emotion, "chat_id": chat_id})
                    response = f"Feeling {emotion.lower()}."
                elif command == "/roll":
                    dice = argument.strip() or "1d20"
                    if not re.fullmatch(r"(?:[1-9]\d?d)?[1-9]\d{0,8}(?:[+-]\d{1,6})?", dice, re.IGNORECASE):
                        raise ValueError("Use dice such as /roll 1d20 or /roll 2d6+1.")
                    from .prompt import substitute_macros
                    response = f"{dice}: " + substitute_macros("{{roll:" + dice + "}}", PromptContext(char="Phoebe"))
                else:
                    hub.companion.queue(hub.companion.control("check_screen", argument))
                    return
                message = store.add_message(chat_id, "assistant", response)
                await hub.broadcast("chat.message", {"chat_id": chat_id, "message": message.view()}, rid)
                return
            raise ValueError("Unknown command. Try /walk, /emote HAPPY, /roll 1d20, /check-screen, /agent <goal>, or /clear.")
        hub.companion.subtitle = ""
        hub.agent.note_user_activity()
        if hub.companion.live is not None or hub.companion.web is not None:
            hub.require_chat(chat_id)
            if hub.companion.web and hub.companion.pending_web:
                raise ValueError("The website brain is already answering a message.")
            msg = store.add_message(chat_id, "user", text)
            await hub.broadcast("chat.message", {"chat_id": chat_id, "message": msg.view()}, rid)
            if hub.companion.live:
                hub.companion.live_chat = chat_id
                hub.companion.live.send_text(text)
            else:
                hub.companion.pending_web[hub.companion.web.ask(text)] = chat_id
            await hub.companion.publish()
            return
        cancel = hub.reserve(chat_id)
        msg = store.add_message(chat_id, "user", text)
        await hub.broadcast("chat.message", {"chat_id": chat_id, "message": msg.view()}, rid)
        hub.launch(chat_id, cancel)

    @on("chat.regenerate", ChatRegenerate)
    async def _regen(ws: WebSocket, p: dict[str, Any], rid: str) -> None:
        target = hub.require_chat(p["chat_id"], p.get("message_id"))
        msgs = store.messages(p["chat_id"])
        if target is None:
            target = next((m for m in reversed(msgs) if m.role == "assistant"), None)
        if target is None or target.role != "assistant":
            await hub.send(ws, make("error", {"message": "Nothing to regenerate."}, rid))
            return
        cancel = hub.reserve(p["chat_id"])
        hub.launch(p["chat_id"], cancel, target)

    @on("chat.swipe", ChatSwipe)
    async def _swipe(ws: WebSocket, p: dict[str, Any], rid: str) -> None:
        hub.require_chat(p["chat_id"], p["message_id"])
        msg = store.select_swipe(p["message_id"], p["index"])
        await hub.broadcast("chat.message", {"chat_id": p["chat_id"], "message": msg.view()}, rid)
        if msg.meta.get("emotion"):
            await hub.broadcast("avatar.emotion", {"emotion": msg.meta["emotion"], "chat_id": p["chat_id"]})

    @on("chat.edit", ChatEdit)
    async def _edit(ws: WebSocket, p: dict[str, Any], rid: str) -> None:
        msg = hub.require_chat(p["chat_id"], p["message_id"])
        assert msg is not None
        msg = store.set_swipe(msg.id, msg.swipe_id, p["text"])
        await hub.broadcast("chat.message", {"chat_id": p["chat_id"], "message": msg.view()}, rid)

    @on("chat.delete", ChatRef)
    async def _delete(ws: WebSocket, p: dict[str, Any], rid: str) -> None:
        hub.require_chat(p["chat_id"], p["message_id"])
        store.delete_message(p["message_id"])
        await hub.broadcast("chat.deleted", {"chat_id": p["chat_id"], "message_id": p["message_id"]}, rid)

    @on("chat.stop", ChatOnly)
    async def _stop(ws: WebSocket, p: dict[str, Any], rid: str) -> None:
        ev = hub.generations.get(p["chat_id"])
        if ev is not None:
            ev.set()

    @on("chat.new", ChatNew)
    async def _new(ws: WebSocket, p: dict[str, Any], rid: str) -> None:
        chat_id = hub.new_chat(p["character_id"])
        store.update_settings({"active_character_id": p["character_id"]})
        await hub.broadcast("chat.opened", {"chat": hub.chat_view(chat_id)}, rid)
        await hub.broadcast("chat.list", {"character_id": p["character_id"], "chats": store.list_chats(p["character_id"])}, rid)

    @on("chat.list", ChatList)
    async def _chat_list(ws: WebSocket, p: dict[str, Any], rid: str) -> None:
        await hub.send(ws, make("chat.list", {"character_id": p["character_id"], "chats": store.list_chats(p["character_id"])}, rid))

    @on("chat.open", ChatOpen)
    async def _chat_open(ws: WebSocket, p: dict[str, Any], rid: str) -> None:
        cid = store.chat_character(p["chat_id"])
        if cid is None:
            raise KeyError("Chat not found.")
        store.update_settings({"active_character_id": cid})
        store.touch_chat(p["chat_id"])
        await hub.broadcast("chat.opened", {"chat": hub.chat_view(p["chat_id"])}, rid)
        await hub.broadcast("chat.list", {"character_id": cid, "chats": store.list_chats(cid)}, rid)

    @on("chat.branch", ChatBranch)
    async def _chat_branch(ws: WebSocket, p: dict[str, Any], rid: str) -> None:
        new_id = store.branch_chat(p["chat_id"], p["message_id"], p.get("swipe_index"))
        cid = store.chat_character(new_id) or ""
        await hub.broadcast("chat.opened", {"chat": hub.chat_view(new_id)}, rid)
        if cid:
            await hub.broadcast("chat.list", {"character_id": cid, "chats": store.list_chats(cid)}, rid)

    @on("chat.rename", ChatRename)
    async def _chat_rename(ws: WebSocket, p: dict[str, Any], rid: str) -> None:
        cid = store.chat_character(p["chat_id"])
        if cid is None:
            raise KeyError("Chat not found.")
        store.rename_chat(p["chat_id"], p["title"])
        await hub.broadcast("chat.list", {"character_id": cid, "chats": store.list_chats(cid)}, rid)

    @on("chat.delete_chat", ChatDeleteChat)
    async def _chat_delete_chat(ws: WebSocket, p: dict[str, Any], rid: str) -> None:
        hub.require_chat(p["chat_id"])
        cid = store.chat_character(p["chat_id"])
        if cid is None:
            raise KeyError("Chat not found.")
        store.delete_chat(p["chat_id"])
        next_chat_id = hub.ensure_chat(cid)
        await hub.broadcast("chat.list", {"character_id": cid, "chats": store.list_chats(cid)}, rid)
        await hub.broadcast("chat.opened", {"chat": hub.chat_view(next_chat_id)}, rid)

    @on("chat.export_jsonl", ChatOnly)
    async def _chat_export_jsonl(ws: WebSocket, p: dict[str, Any], rid: str) -> None:
        cid = store.chat_character(p["chat_id"])
        if cid is None:
            raise KeyError("Chat not found.")
        found = store.get_character(cid)
        char_name = found[0]["data"]["name"] if found else "Character"
        user_name = str(hub.settings().get("user_name") or "User")
        jsonl = store.export_chat_jsonl(p["chat_id"], char_name, user_name)
        chat_meta = store.get_chat(p["chat_id"]) or {}
        fname = safe_filename(str(chat_meta.get("title") or char_name)) + ".jsonl"
        await hub.send(
            ws,
            make("chat.exported", {"chat_id": p["chat_id"], "filename": fname, "data_base64": base64.b64encode(jsonl.encode("utf-8")).decode("ascii")}, rid),
        )

    @on("chat.import_jsonl", ChatImportJsonl)
    async def _chat_import_jsonl(ws: WebSocket, p: dict[str, Any], rid: str) -> None:
        if store.get_character(p["character_id"]) is None:
            raise KeyError("Character not found.")
        try:
            raw_bytes = base64.b64decode(p["data_base64"], validate=True)
        except ValueError as exc:
            raise ValueError(f"File is not valid base64: {exc}") from exc
        if len(raw_bytes) > 16 * 1024 * 1024:
            raise ValueError("JSONL transcript exceeds the 16 MiB limit.")
        title = Path(p["filename"]).stem or "Imported chat"
        new_id = store.import_chat_jsonl(p["character_id"], title, raw_bytes.decode("utf-8-sig"))
        await hub.broadcast("chat.list", {"character_id": p["character_id"], "chats": store.list_chats(p["character_id"])}, rid)
        await hub.broadcast("chat.opened", {"chat": hub.chat_view(new_id)}, rid)

    @on("character.import", CharacterImport)
    async def _import(ws: WebSocket, p: dict[str, Any], rid: str) -> None:
        try:
            data = base64.b64decode(p["data_base64"], validate=True)
        except ValueError as exc:
            raise CardError(f"File is not valid base64: {exc}") from exc
        card, avatar = parse_card_bytes(p["filename"], data)
        cid = store.save_character(card, avatar)
        summary = next(c for c in store.list_characters() if c["id"] == cid)
        await hub.broadcast("character.saved", {"character": summary}, rid)

    @on("character.get", CharacterRef)
    async def _character_get(ws: WebSocket, p: dict[str, Any], rid: str) -> None:
        found = store.get_character(p["character_id"])
        if found is None:
            raise KeyError("character not found")
        await hub.send(ws, make("character.detail", {"character_id": p["character_id"], "card": found[0]}, rid))

    @on("character.update", CharacterUpdate)
    async def _character_update(ws: WebSocket, p: dict[str, Any], rid: str) -> None:
        found = store.get_character(p["character_id"])
        if found is None:
            raise KeyError("character not found")
        existing, avatar = found
        merged = copy.deepcopy(existing)
        patch = p["patch"] if isinstance(p["patch"], dict) else {}
        data = merged.setdefault("data", {})
        editable_fields = (
            "name",
            "description",
            "personality",
            "scenario",
            "first_mes",
            "mes_example",
            "creator_notes",
            "system_prompt",
            "post_history_instructions",
            "alternate_greetings",
            "tags",
            "creator",
            "character_version",
        )
        for field in editable_fields:
            if field in patch:
                data[field] = patch[field]

        if isinstance(patch.get("extensions"), dict):
            ext = data.setdefault("extensions", {})
            for k, v in patch["extensions"].items():
                if k == "depth_prompt" and isinstance(v, dict):
                    dp = ext.setdefault("depth_prompt", {})
                    dp.update(v)
                else:
                    ext[k] = v

        if "character_book" in patch:
            if patch["character_book"] is None:
                data.pop("character_book", None)
            elif isinstance(patch["character_book"], dict):
                old_book = data.get("character_book") if isinstance(data.get("character_book"), dict) else {}
                new_book = copy.deepcopy(old_book)
                new_book.update(patch["character_book"])
                data["character_book"] = new_book

        normalized = normalize_card(merged)
        store.save_character(normalized, avatar, character_id=p["character_id"])
        summary = next(c for c in store.list_characters() if c["id"] == p["character_id"])
        await hub.broadcast("character.saved", {"character": summary}, rid)
        await hub.broadcast("character.detail", {"character_id": p["character_id"], "card": normalized}, rid)

    @on("lorebook.list")
    async def _lorebook_list(ws: WebSocket, p: dict[str, Any], rid: str) -> None:
        await hub.send(ws, make("lorebook.list", {"lorebooks": store.list_lorebooks()}, rid))

    @on("lorebook.get", LorebookRef)
    async def _lorebook_get(ws: WebSocket, p: dict[str, Any], rid: str) -> None:
        lb = store.get_lorebook(p["lorebook_id"])
        if lb is None:
            raise KeyError("Lorebook not found.")
        await hub.send(ws, make("lorebook.detail", {"lorebook": lb}, rid))

    @on("lorebook.save", LorebookSave)
    async def _lorebook_save(ws: WebSocket, p: dict[str, Any], rid: str) -> None:
        lid = store.save_lorebook(p["name"], p["book"], enabled=p["enabled"], lorebook_id=p.get("lorebook_id"))
        lb = store.get_lorebook(lid)
        await hub.broadcast("lorebook.list", {"lorebooks": store.list_lorebooks()}, rid)
        if lb is not None:
            await hub.send(ws, make("lorebook.detail", {"lorebook": lb}, rid))

    @on("lorebook.delete", LorebookRef)
    async def _lorebook_delete(ws: WebSocket, p: dict[str, Any], rid: str) -> None:
        store.delete_lorebook(p["lorebook_id"])
        await hub.broadcast("lorebook.list", {"lorebooks": store.list_lorebooks()}, rid)

    @on("avatar.list")
    async def _avatar_list(ws: WebSocket, p: dict[str, Any], rid: str) -> None:
        await hub.send(ws, make("avatar.packs", {"packs": hub.avatars.list_packs()}, rid))

    @on("avatar.save_pack", AvatarPackSave)
    async def _avatar_save_pack(ws: WebSocket, p: dict[str, Any], rid: str) -> None:
        pack = hub.avatars.save_pack(
            p["manifest"],
            pack_id=p.get("pack_id"),
            asset_filename=p.get("asset_filename"),
            asset_base64=p.get("asset_base64"),
        )
        await hub.broadcast("avatar.packs", {"packs": hub.avatars.list_packs(), "saved": pack}, rid)

    @on("avatar.delete_pack", AvatarPackRef)
    async def _avatar_delete_pack(ws: WebSocket, p: dict[str, Any], rid: str) -> None:
        hub.avatars.delete_pack(p["pack_id"])
        if hub.settings().get("avatar_pack_id") == p["pack_id"]:
            store.update_settings({"avatar_pack_id": BUILTIN_PACK_ID})
            await hub.broadcast("settings.changed", {"settings": hub.public_settings()}, rid)
        await hub.broadcast("avatar.packs", {"packs": hub.avatars.list_packs()}, rid)

    @on("character.select", CharacterRef)
    async def _select(ws: WebSocket, p: dict[str, Any], rid: str) -> None:
        if store.get_character(p["character_id"]) is None:
            raise KeyError("character not found")
        store.update_settings({"active_character_id": p["character_id"]})
        await hub.broadcast("state.snapshot", hub.snapshot(), rid)

    @on("character.export", CharacterExport)
    async def _export(ws: WebSocket, p: dict[str, Any], rid: str) -> None:
        found = store.get_character(p["character_id"])
        if found is None:
            raise KeyError("character not found")
        card, avatar = found
        name = safe_filename(card["data"]["name"])
        if p["format"] == "json":
            data = json.dumps(to_v2(card), ensure_ascii=False, indent=2).encode("utf-8")
            filename = f"{name}.json"
        else:
            base = avatar or (ASSETS / "default_avatar.png").read_bytes()
            data = write_png_card(base, card)
            filename = f"{name}.png"
        await hub.send(
            ws,
            make("character.exported", {"character_id": p["character_id"], "filename": filename, "data_base64": base64.b64encode(data).decode()}, rid),
        )

    @on("settings.update", SettingsUpdate)
    async def _settings(ws: WebSocket, p: dict[str, Any], rid: str) -> None:
        patch = {k: v for k, v in p["patch"].items() if k in DEFAULT_SETTINGS and v is not None}
        # the UI only ever sees booleans for secrets; ignore those echoes
        for k in SECRET_KEYS:
            if isinstance(patch.get(k), bool):
                patch.pop(k)
        store.update_settings(patch)
        if patch.get("pet_blindfold") is True:
            hub.agent.broker.revoke_all_vision()
        await hub.broadcast("settings.changed", {"settings": hub.public_settings()}, rid)
        await hub.companion.configure()
        await hub.agent.publish()

    @on("companion.control", CompanionControl)
    async def _companion(ws: WebSocket, p: dict[str, Any], rid: str) -> None:
        hub.companion.queue(hub.companion.control(p["action"], p.get("text", "")))

    @on("approval.decide", ApprovalDecision)
    async def _approval(ws: WebSocket, p: dict[str, Any], rid: str) -> None:
        await hub.companion.decide(p["call_id"], p["allow"])

    @on("prompt.inspect", ChatOnly)
    async def _inspect(ws: WebSocket, p: dict[str, Any], rid: str) -> None:
        last = hub.last_prompt.get(p["chat_id"]) or {"chat_id": p["chat_id"], "messages": [], "token_estimate": 0}
        await hub.send(ws, make("prompt.last", last, rid))

    @on("context.active_window")
    async def _active_window(ws: WebSocket, p: dict[str, Any], rid: str) -> None:
        hub.active_window = str(p.get("title", ""))[:200]
        hub.agent.note_active_window(hub.active_window)

    # -- Milestone 4: Agent, MCP, Permissions, Heartbeat, Scoped Vision --
    @on("agent.mcp_save", AgentMcpSave)
    async def _agent_mcp_save(ws: WebSocket, p: dict[str, Any], rid: str) -> None:
        store.save_mcp_server(
            name=p["name"],
            command=p["command"],
            args=p["args"],
            env=p["env"],
            enabled=p["enabled"],
            require_approval=p["require_approval"],
            timeout_sec=p["timeout_sec"],
            server_id=p.get("server_id"),
        )
        await hub.agent.publish()

    @on("agent.mcp_delete", AgentMcpRef)
    async def _agent_mcp_delete(ws: WebSocket, p: dict[str, Any], rid: str) -> None:
        await hub.agent.mcp.disconnect(p["server_id"])
        store.delete_mcp_server(p["server_id"])
        await hub.agent.publish()

    @on("agent.mcp_connect", AgentMcpRef)
    async def _agent_mcp_connect(ws: WebSocket, p: dict[str, Any], rid: str) -> None:
        await hub.agent.mcp.connect(p["server_id"])

    @on("agent.mcp_disconnect", AgentMcpRef)
    async def _agent_mcp_disconnect(ws: WebSocket, p: dict[str, Any], rid: str) -> None:
        await hub.agent.mcp.disconnect(p["server_id"])

    @on("agent.mcp_call", AgentMcpCall)
    async def _agent_mcp_call(ws: WebSocket, p: dict[str, Any], rid: str) -> None:
        async def run_call() -> None:
            res = await hub.agent.mcp.execute_tool(p["server_id"], p["tool_name"], p["arguments"])
            await hub.broadcast("agent.mcp_result", res, rid)

        task = asyncio.create_task(run_call())
        hub.tasks.add(task)
        task.add_done_callback(hub.tasks.discard)

    @on("agent.approval_decide", ApprovalDecision)
    async def _agent_approval_decide(ws: WebSocket, p: dict[str, Any], rid: str) -> None:
        await hub.agent.broker.decide(p["call_id"], p["allow"])

    @on("agent.trigger_save", AgentTriggerSave)
    async def _agent_trigger_save(ws: WebSocket, p: dict[str, Any], rid: str) -> None:
        store.save_heartbeat_trigger(
            name=p["name"],
            kind=p["kind"],
            enabled=p["enabled"],
            interval_sec=p["interval_sec"],
            cooldown_sec=p["cooldown_sec"],
            match_pattern=p["match_pattern"],
            action=p["action"],
            prompt=p["prompt"],
            trigger_id=p.get("trigger_id"),
        )
        await hub.agent.publish()

    @on("agent.trigger_delete", AgentTriggerRef)
    async def _agent_trigger_delete(ws: WebSocket, p: dict[str, Any], rid: str) -> None:
        store.delete_heartbeat_trigger(p["trigger_id"])
        await hub.agent.publish()

    @on("agent.trigger_run", AgentTriggerRef)
    async def _agent_trigger_run(ws: WebSocket, p: dict[str, Any], rid: str) -> None:
        trig = next((t for t in store.list_heartbeat_triggers() if t["id"] == p["trigger_id"]), None)
        if trig is None:
            raise KeyError("Trigger not found.")
        await hub.agent.heartbeat.fire_trigger(trig)

    @on("agent.task_events", AgentTaskRef)
    async def _agent_task_events(ws: WebSocket, p: dict[str, Any], rid: str) -> None:
        await hub.send(
            ws,
            make("agent.task_events", {"task_id": p["task_id"], "events": store.list_agent_events(p["task_id"])}, rid),
        )

    @on("agent.vision_capture", AgentVisionCapture)
    async def _agent_vision_capture(ws: WebSocket, p: dict[str, Any], rid: str) -> None:
        try:
            shot = await asyncio.to_thread(hub.agent.capture_once)
        except PermissionError as exc:
            await hub.agent.publish()
            raise ValueError(str(exc)) from exc
        await hub.agent.publish()
        await hub.send(ws, make("agent.vision_result", shot, rid))

    @on("agent.openclaw_ping")
    async def _agent_openclaw_ping(ws: WebSocket, p: dict[str, Any], rid: str) -> None:
        await hub.agent.openclaw.check_health()
        await hub.agent.publish()

    @on("agent.openclaw_run", AgentOpenClawRun)
    async def _agent_openclaw_run(ws: WebSocket, p: dict[str, Any], rid: str) -> None:
        if not hub.settings().get("openclaw_enabled", False):
            raise ValueError("Enable OpenClaw computer agent in Agent & MCP settings first.")
        ctx_note = f"Active window: {hub.active_window}" if hub.active_window else ""
        hub.agent.launch_openclaw_task(p["goal"], context=ctx_note, chat_id=p.get("chat_id"))

    @app.websocket("/ws")
    async def ws_endpoint(ws: WebSocket, token_q: str = Query("", alias="token")) -> None:
        origin = ws.headers.get("origin")
        if (origin and origin not in ALLOWED_ORIGINS) or not secrets.compare_digest(token_q.encode(), token.encode()):
            await ws.close(code=4401)
            return
        await ws.accept()
        hub.clients.add(ws)
        try:
            while True:
                raw = await ws.receive_text()
                if len(raw.encode("utf-8")) > MAX_FRAME_BYTES:
                    await ws.close(code=1009)
                    break
                await dispatch(ws, raw)
        except WebSocketDisconnect:
            pass
        finally:
            hub.clients.discard(ws)

    async def dispatch(ws: WebSocket, raw: str) -> None:
        rid = None
        try:
            frame = Envelope.model_validate_json(raw)
            rid = frame.id
            type_ = frame.type
            entry = handlers.get(type_)
            if entry is None:
                raise ValueError(f"Unknown event type: {type_}")
            model, fn = entry
            payload = frame.payload
            if model is not None:
                payload = model.model_validate(payload).model_dump(exclude_unset=True)
            await fn(ws, payload, rid or "")
        except ValidationError as exc:
            await hub.send(ws, make("error", {"message": f"Invalid payload: {exc.errors()[0].get('msg')}"}, rid))
        except (CardError, KeyError, ValueError, json.JSONDecodeError) as exc:
            await hub.send(ws, make("error", {"message": str(exc).strip("'")}, rid))
        except Exception as exc:  # never kill the socket on a handler bug
            logger.exception("Handler failed")
            await hub.send(ws, make("error", {"message": "Internal sidecar error. See local logs for details."}, rid))

    def _auth(t: str) -> None:
        if not secrets.compare_digest(t.encode(), token.encode()):
            raise HTTPException(status_code=401)

    @app.get("/health")
    async def health() -> dict[str, Any]:
        return {"ok": True, "version": __version__, "protocol": PROTOCOL_VERSION}

    @app.get("/avatar/{character_id}")
    async def avatar(character_id: str, token_q: str = Query("", alias="token")) -> Response:
        _auth(token_q)
        found = store.get_character(character_id)
        if found is None:
            raise HTTPException(status_code=404)
        png = found[1] or (ASSETS / "default_avatar.png").read_bytes()
        return Response(content=png, media_type="image/png", headers={"Cache-Control": "private, max-age=60", "Referrer-Policy": "no-referrer"})

    @app.get("/avatar-pack/{pack_id}/{filename:path}")
    async def avatar_pack_asset(pack_id: str, filename: str, token_q: str = Query("", alias="token")) -> Response:
        _auth(token_q)
        try:
            content, media_type = hub.avatars.read_asset(pack_id, filename)
        except AvatarPackError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail="Not found") from exc
        return Response(content=content, media_type=media_type, headers={"Cache-Control": "private, max-age=60", "Referrer-Policy": "no-referrer"})

    return app


def seed_default_character(store: Store) -> None:
    """First run: import the bundled Phoebe Chubby card so there's someone to talk to."""
    if store.list_characters():
        return
    card_path = ASSETS / "phoebe_chubby.png"
    if not card_path.is_file():
        return
    try:
        card, avatar = parse_card_bytes(card_path.name, card_path.read_bytes())
        cid = store.save_character(card, avatar)
        store.update_settings({"active_character_id": cid})
    except CardError as exc:
        logger.warning("Bundled card is invalid: %s", exc)


__all__ = ["create_app", "Hub", "DEFAULT_SETTINGS"]
