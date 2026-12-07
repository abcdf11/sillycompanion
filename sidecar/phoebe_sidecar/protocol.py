"""Wire protocol (v1) between the sidecar and the Tauri windows.

See docs/ARCHITECTURE.md for the full table. Every frame is an :class:`Envelope`;
request payloads are validated with the models below before handlers run.
"""

from __future__ import annotations

import time
import uuid
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

PROTOCOL_VERSION = 1


class Envelope(BaseModel):
    v: Literal[1] = PROTOCOL_VERSION
    type: str = Field(min_length=1, max_length=100)
    id: str = Field(default_factory=lambda: uuid.uuid4().hex, min_length=1, max_length=128)
    re: str | None = None
    ts: float = Field(default_factory=time.time)
    payload: dict[str, Any] = Field(default_factory=dict)


def make(type_: str, payload: dict[str, Any] | None = None, re: str | None = None) -> dict[str, Any]:
    return Envelope(type=type_, payload=payload or {}, re=re).model_dump()


# --- client -> sidecar payloads -------------------------------------------
class Hello(BaseModel):
    client: Literal["pet", "studio", "other"] = "other"
    version: str = ""


class ChatSend(BaseModel):
    chat_id: str | None = None
    text: str = Field(min_length=1, max_length=20000)


class ChatRegenerate(BaseModel):
    chat_id: str
    message_id: str | None = None  # default: last assistant message


class ChatSwipe(BaseModel):
    chat_id: str
    message_id: str
    index: int = Field(ge=0)


class ChatEdit(BaseModel):
    chat_id: str
    message_id: str
    text: str = Field(max_length=20000)


class ChatRef(BaseModel):
    chat_id: str
    message_id: str


class ChatOnly(BaseModel):
    chat_id: str


class ChatNew(BaseModel):
    character_id: str


class ChatList(BaseModel):
    character_id: str


class ChatOpen(BaseModel):
    chat_id: str


class ChatBranch(BaseModel):
    chat_id: str
    message_id: str
    swipe_index: int | None = Field(default=None, ge=0)


class ChatRename(BaseModel):
    chat_id: str
    title: str = Field(min_length=1, max_length=120)


class ChatDeleteChat(BaseModel):
    chat_id: str


class ChatImportJsonl(BaseModel):
    character_id: str
    filename: str
    data_base64: str


class CharacterImport(BaseModel):
    filename: str
    data_base64: str


class CharacterRef(BaseModel):
    character_id: str


class CharacterUpdate(BaseModel):
    character_id: str
    patch: dict[str, Any]


class CharacterExport(BaseModel):
    character_id: str
    format: Literal["png", "json"] = "png"


class LorebookRef(BaseModel):
    lorebook_id: str


class LorebookSave(BaseModel):
    lorebook_id: str | None = None
    name: str = Field(min_length=1, max_length=120)
    enabled: bool = True
    book: dict[str, Any] = Field(default_factory=dict)


class AvatarPackRef(BaseModel):
    pack_id: str = Field(min_length=1, max_length=120)


class AvatarPackSave(BaseModel):
    pack_id: str | None = None
    manifest: dict[str, Any] = Field(default_factory=dict)
    asset_filename: str | None = Field(default=None, max_length=255)
    asset_base64: str | None = None


class AgentMcpSave(BaseModel):
    server_id: str | None = None
    name: str = Field(min_length=1, max_length=120)
    command: str = Field(min_length=1, max_length=500)
    args: list[str] = Field(default_factory=list)
    env: dict[str, str] = Field(default_factory=dict)
    enabled: bool = True
    require_approval: bool = True
    timeout_sec: float = Field(default=20.0, ge=1.0, le=120.0)


class AgentMcpRef(BaseModel):
    server_id: str = Field(min_length=1, max_length=128)


class AgentMcpCall(BaseModel):
    server_id: str = Field(min_length=1, max_length=128)
    tool_name: str = Field(min_length=1, max_length=160)
    arguments: dict[str, Any] = Field(default_factory=dict)


class AgentTriggerSave(BaseModel):
    trigger_id: str | None = None
    name: str = Field(min_length=1, max_length=120)
    kind: Literal["interval", "idle", "app_change"]
    enabled: bool = True
    interval_sec: int = Field(default=300, ge=5, le=86400)
    cooldown_sec: int = Field(default=120, ge=5, le=86400)
    match_pattern: str = Field(default="", max_length=200)
    action: Literal["silent", "animate", "chat"] = "animate"
    prompt: str = Field(default="", max_length=2000)


class AgentTriggerRef(BaseModel):
    trigger_id: str = Field(min_length=1, max_length=128)


class AgentTaskRef(BaseModel):
    task_id: str = Field(min_length=1, max_length=128)


class AgentVisionCapture(BaseModel):
    max_width: int = Field(default=768, ge=128, le=1920)


class AgentOpenClawRun(BaseModel):
    goal: str = Field(min_length=1, max_length=4000)
    chat_id: str | None = None


class SettingsPatch(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)
    user_name: str | None = Field(default=None, min_length=1, max_length=100)
    persona_description: str | None = Field(default=None, max_length=20000)
    model: str | None = Field(default=None, min_length=1, max_length=250)
    api_base: str | None = Field(default=None, max_length=2000, pattern=r"^(https?://\S+)?$")
    api_key: str | None = Field(default=None, max_length=4000)
    temperature: float | None = Field(default=None, ge=0, le=2)
    top_p: float | None = Field(default=None, ge=0, le=1)
    max_tokens: int | None = Field(default=None, ge=1, le=32768)
    min_p: float | None = Field(default=None, ge=0, le=1)
    top_k: int | None = Field(default=None, ge=0, le=1000)
    repetition_penalty: float | None = Field(default=None, gt=0, le=2)
    frequency_penalty: float | None = Field(default=None, ge=-2, le=2)
    presence_penalty: float | None = Field(default=None, ge=-2, le=2)
    max_history_messages: int | None = Field(default=None, ge=1, le=500)
    context_limit: int | None = Field(default=None, ge=0, le=2000000)
    prompt_blocks: list[dict[str, Any]] | None = None
    authors_note: str | None = Field(default=None, max_length=20000)
    authors_note_depth: int | None = Field(default=None, ge=0, le=200)
    authors_note_role: Literal["system", "user", "assistant"] | None = None
    lorebook_scan_depth: int | None = Field(default=None, ge=0, le=200)
    lorebook_budget_tokens: int | None = Field(default=None, ge=0, le=500000)
    lorebook_recursive: bool | None = None
    lorebook_case_sensitive: bool | None = None
    lorebook_match_whole_words: bool | None = None
    main_prompt: str | None = Field(default=None, max_length=20000)
    jailbreak_prompt: str | None = Field(default=None, max_length=20000)
    nsfw_prompt: str | None = Field(default=None, max_length=20000)
    prefer_character_prompt: bool | None = None
    prefer_character_jailbreak: bool | None = None
    tag_instructions: bool | None = None
    pet_roam: bool | None = None
    pet_perch: bool | None = None
    pet_idle_motion: bool | None = None
    pet_reduced_motion: bool | None = None
    pet_always_on_top: bool | None = None
    pet_blindfold: bool | None = None
    avatar_pack_id: str | None = Field(default=None, min_length=1, max_length=120)
    voice_enabled: bool | None = None
    pc_control_enabled: bool | None = None
    legacy_persona_enabled: bool | None = None
    gemini_api_key: str | None = Field(default=None, max_length=4000)
    live_model: str | None = Field(default=None, min_length=1, max_length=250)
    live_voice: str | None = Field(default=None, min_length=1, max_length=100)
    heartbeat_enabled: bool | None = None
    heartbeat_quiet_start: int | None = Field(default=None, ge=0, le=23)
    heartbeat_quiet_end: int | None = Field(default=None, ge=0, le=23)
    heartbeat_allow_chat: bool | None = None
    agent_tool_instructions: bool | None = None
    openclaw_enabled: bool | None = None
    openclaw_url: str | None = Field(default=None, max_length=2000, pattern=r"^(https?://\S+)?$")
    openclaw_token: str | None = Field(default=None, max_length=4000)
    openclaw_model: str | None = Field(default=None, min_length=1, max_length=250)
    openclaw_require_approval: bool | None = None


class CompanionControl(BaseModel):
    action: Literal["start_live", "stop_live", "ptt_start", "ptt_stop", "mic_start", "mic_stop", "install_whisper", "check_screen", "share_screen", "listen_pc", "stop_screen", "stop_pc", "web_start", "web_login", "web_finish", "web_stop", "poke", "grab", "stop_speaking"]
    text: str = Field(default="", max_length=2000)


class ApprovalDecision(BaseModel):
    call_id: str = Field(min_length=1, max_length=128)
    allow: bool


class SettingsUpdate(BaseModel):
    patch: SettingsPatch


__all__ = [
    "PROTOCOL_VERSION",
    "Envelope",
    "make",
    "Hello",
    "ChatSend",
    "ChatRegenerate",
    "ChatSwipe",
    "ChatEdit",
    "ChatRef",
    "ChatOnly",
    "ChatNew",
    "ChatList",
    "ChatOpen",
    "ChatBranch",
    "ChatRename",
    "ChatDeleteChat",
    "ChatImportJsonl",
    "CharacterImport",
    "CharacterRef",
    "CharacterUpdate",
    "CharacterExport",
    "LorebookRef",
    "LorebookSave",
    "AvatarPackRef",
    "AvatarPackSave",
    "AgentMcpSave",
    "AgentMcpRef",
    "AgentMcpCall",
    "AgentTriggerSave",
    "AgentTriggerRef",
    "AgentTaskRef",
    "AgentVisionCapture",
    "SettingsUpdate",
]
