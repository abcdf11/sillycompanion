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


class AttachmentRef(BaseModel):
    filename: str = Field(min_length=1, max_length=160)
    mime: str = Field(default="image/png", max_length=80)
    width: int = Field(default=0, ge=0)
    height: int = Field(default=0, ge=0)
    caption: str = Field(default="", max_length=2000)
    kind: Literal["attachment", "generated"] = "attachment"
    prompt: str = Field(default="", max_length=2000)


class ChatSend(BaseModel):
    chat_id: str | None = None
    text: str = Field(default="", max_length=20000)
    attachments: list[AttachmentRef] = Field(default_factory=list, max_length=6)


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


class AvatarPackAsset(BaseModel):
    path: str = Field(min_length=1, max_length=500)
    data_base64: str


class AvatarPackSave(BaseModel):
    pack_id: str | None = None
    manifest: dict[str, Any] = Field(default_factory=dict)
    asset_filename: str | None = Field(default=None, max_length=255)
    asset_base64: str | None = None
    assets: list[AvatarPackAsset] | None = None


class AvatarCubismCoreUpload(BaseModel):
    filename: str = Field(min_length=1, max_length=255)
    data_base64: str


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


class PresetImport(BaseModel):
    preset: dict[str, Any]


class PresetExport(BaseModel):
    name: str = Field(default="SillyCompanion Preset", min_length=1, max_length=120)


class PresetSave(BaseModel):
    preset_id: str | None = None
    name: str = Field(min_length=1, max_length=120)
    kind: Literal["chat_completion", "instruct", "sampler", "full"] = "chat_completion"
    data: dict[str, Any] | None = None


class PresetRef(BaseModel):
    preset_id: str = Field(min_length=1, max_length=128)


class ThemeImport(BaseModel):
    theme: dict[str, Any]
    filename: str = Field(default="", max_length=200)


class ThemeSave(BaseModel):
    theme_id: str | None = None
    name: str = Field(min_length=1, max_length=120)
    data: dict[str, Any]


class ThemeRef(BaseModel):
    theme_id: str = Field(min_length=1, max_length=128)


class ThemeExport(BaseModel):
    theme_id: str | None = Field(default=None, max_length=128)


class ChatSummarySet(BaseModel):
    chat_id: str = Field(min_length=1, max_length=128)
    summary: str = Field(default="", max_length=20000)


class MemorySearch(BaseModel):
    query: str = Field(min_length=1, max_length=2000)
    character_id: str | None = None
    limit: int = Field(default=8, ge=1, le=50)


class MemoryList(BaseModel):
    character_id: str | None = None
    limit: int = Field(default=50, ge=1, le=200)


class MemoryDelete(BaseModel):
    memory_id: str = Field(min_length=1, max_length=128)


class MemoryReindex(BaseModel):
    character_id: str | None = None
    limit: int = Field(default=200, ge=1, le=2000)


class BackendListModels(BaseModel):
    backend: str = "litellm"
    api_base: str = ""
    api_key: str = ""


class ModelPresetApply(BaseModel):
    preset_id: str = Field(min_length=1, max_length=80)


class RegexSave(BaseModel):
    script_id: str | None = None
    name: str = Field(min_length=1, max_length=120)
    enabled: bool = True
    find_regex: str = Field(min_length=1, max_length=500)
    replace_string: str = Field(default="", max_length=4000)
    placement: list[Literal["user_input", "ai_output", "prompt"]] = Field(default_factory=lambda: ["ai_output"])
    min_depth: int = Field(default=0, ge=0, le=500)
    max_depth: int = Field(default=0, ge=0, le=500)
    trim_strings: list[str] = Field(default_factory=list)


class RegexRef(BaseModel):
    script_id: str = Field(min_length=1, max_length=128)


class QuickReplySave(BaseModel):
    reply_id: str | None = None
    label: str = Field(min_length=1, max_length=80)
    command: str = Field(min_length=1, max_length=4000)
    icon: str = Field(default="", max_length=16)
    enabled: bool = True


class QuickReplyRef(BaseModel):
    reply_id: str = Field(min_length=1, max_length=128)


class ScriptRun(BaseModel):
    script: str = Field(min_length=1, max_length=8000)
    chat_id: str | None = None


class GroupSave(BaseModel):
    group_id: str | None = None
    name: str = Field(min_length=1, max_length=120)
    member_ids: list[str] = Field(default_factory=list)
    muted_ids: list[str] = Field(default_factory=list)
    activation_strategy: Literal["natural", "list", "pooled", "manual"] = "natural"
    allow_self_responses: bool = False


class GroupRef(BaseModel):
    group_id: str = Field(min_length=1, max_length=128)


class GroupTrigger(BaseModel):
    group_id: str = Field(min_length=1, max_length=128)
    character_id: str | None = None


class DataBankUpload(BaseModel):
    name: str = Field(min_length=1, max_length=160)
    content: str = Field(min_length=1, max_length=500000)
    scope: Literal["global", "character", "chat"] = "global"
    scope_id: str = ""


class DataBankRef(BaseModel):
    doc_id: str = Field(min_length=1, max_length=128)
    enabled: bool = True


class DataBankSearch(BaseModel):
    query: str = Field(min_length=1, max_length=2000)
    character_id: str | None = None
    chat_id: str | None = None
    limit: int = Field(default=6, ge=1, le=20)


class ImageGenerate(BaseModel):
    prompt: str = Field(default="", max_length=2000)
    chat_id: str | None = None
    mode: Literal["prompt", "scene", "you", "me", "background", "last"] = "prompt"


class ImageListModels(BaseModel):
    provider: Literal["pollinations", "a1111", "comfyui", "sd_cpp", "openai"] | None = None
    url: str | None = Field(default=None, max_length=2000)
    model: str | None = Field(default=None, max_length=500)


class VisionCaption(BaseModel):
    filename: str = Field(min_length=1, max_length=160)
    kind: Literal["attachment", "generated"] = "attachment"
    prompt: str = Field(default="", max_length=1000)


class TranslateRequest(BaseModel):
    text: str = Field(min_length=1, max_length=12000)
    target_lang: str = Field(default="en", min_length=1, max_length=24)
    message_id: str | None = None


class TtsModelRegisterPath(BaseModel):
    model_path: str = Field(min_length=1, max_length=1000)
    name: str = Field(default="", max_length=120)
    engine: Literal["auto", "piper_onnx", "kokoro_onnx", "gpt_sovits_ref"] = "auto"
    config_path: str = Field(default="", max_length=1000)
    voices_path: str = Field(default="", max_length=1000)
    voice: str = Field(default="", max_length=200)
    prompt_text: str = Field(default="", max_length=2000)
    lang: str = Field(default="en", max_length=40)


class TtsModelRef(BaseModel):
    model_id: str = Field(min_length=1, max_length=128)


class TtsModelTest(BaseModel):
    text: str = Field(default="Hello! Your local voice model is ready.", min_length=1, max_length=400)


class S2sModelRegister(BaseModel):
    model_path: str = Field(default="", max_length=1000)
    name: str = Field(default="", max_length=120)
    engine: Literal["auto", "haru_gguf", "haru_hf", "moshi_local", "custom_s2s"] = "auto"
    server_command: str = Field(default="", max_length=1000)
    ref_audio_path: str = Field(default="", max_length=1000)
    endpoint: str = Field(default="", max_length=1000)
    sample_rate: int = Field(default=24000, ge=8000, le=48000)
    frame_ms: int = Field(default=133, ge=20, le=500)
    full_duplex: bool = True
    create_live_profile: bool = True


class S2sModelRef(BaseModel):
    model_id: str = Field(min_length=1, max_length=128)


class SongCoverModelRegister(BaseModel):
    model_path: str = Field(default="", max_length=1000)
    index_path: str = Field(default="", max_length=1000)
    ref_audio_path: str = Field(default="", max_length=1000)
    name: str = Field(default="", max_length=120)
    engine: Literal["auto", "ai_rvc", "rvc_v2", "sovits_svc", "seed_vc", "rvc_api"] = "auto"
    api_url: str = Field(default="", max_length=1000)
    command_template: str = Field(default="", max_length=1000)
    default_pitch: int = Field(default=0, ge=-12, le=12)
    f0_method: Literal["rmvpe", "fcpe", "crepe", "harvest"] = "rmvpe"


class SongCoverModelRef(BaseModel):
    model_id: str = Field(min_length=1, max_length=128)


class SongCoverTrackRef(BaseModel):
    track_id: str = Field(min_length=1, max_length=128)


class SongCoverPing(BaseModel):
    api_url: str = Field(default="http://127.0.0.1:7860", max_length=1000)


class SingAlongStart(BaseModel):
    model_id: str = Field(min_length=1, max_length=128)
    pitch_shift: int = Field(default=0, ge=-12, le=12)
    index_rate: float = Field(default=0.5, ge=0.0, le=1.0)
    f0_method: Literal["rmvpe", "fcpe", "crepe", "harvest"] = "fcpe"
    block_sec: float = Field(default=0.2, ge=0.1, le=1.0)
    context_sec: float = Field(default=0.5, ge=0.25, le=3.0)
    crossfade_ms: float = Field(default=60.0, ge=10.0, le=200.0)
    chunk_sec: float | None = Field(default=None, ge=0.0, le=10.0)  # legacy, ignored
    isolate_vocals: bool = True
    separate_vocals: bool = False
    echo_safe: bool = True
    vocal_gain: float = Field(default=0.85, ge=0.1, le=2.0)
    music_passthrough: bool = False
    music_gain: float = Field(default=1.0, ge=0.0, le=1.5)
    remove_original_vocals: bool = True
    capture_device: str = Field(default="", max_length=250)
    output_device: str = Field(default="", max_length=250)


class SettingsPatch(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)
    user_name: str | None = Field(default=None, min_length=1, max_length=100)
    persona_description: str | None = Field(default=None, max_length=20000)
    model: str | None = Field(default=None, min_length=1, max_length=250)
    api_base: str | None = Field(default=None, max_length=2000, pattern=r"^(https?://\S+)?$")
    api_key: str | None = Field(default=None, max_length=4000)
    api_mode: Literal["chat", "text"] | None = None
    backend: Literal["litellm", "koboldcpp", "llamacpp", "ooba_text", "novelai", "horde"] | None = None
    instruct_template: str | None = Field(default=None, max_length=60)
    novelai_api_key: str | None = Field(default=None, max_length=4000)
    horde_api_key: str | None = Field(default=None, max_length=4000)
    temperature: float | None = Field(default=None, ge=0, le=2)
    top_p: float | None = Field(default=None, ge=0, le=1)
    max_tokens: int | None = Field(default=None, ge=1, le=32768)
    min_p: float | None = Field(default=None, ge=0, le=1)
    top_k: int | None = Field(default=None, ge=0, le=1000)
    repetition_penalty: float | None = Field(default=None, gt=0, le=2)
    typical_p: float | None = Field(default=None, ge=0, le=1)
    top_a: float | None = Field(default=None, ge=0, le=2)
    tfs: float | None = Field(default=None, ge=0, le=1)
    smoothing_factor: float | None = Field(default=None, ge=0, le=10)
    mirostat_mode: int | None = Field(default=None, ge=0, le=2)
    mirostat_tau: float | None = Field(default=None, ge=0, le=20)
    mirostat_eta: float | None = Field(default=None, ge=0, le=1)
    dry_multiplier: float | None = Field(default=None, ge=0, le=5)
    dry_base: float | None = Field(default=None, ge=1, le=4)
    dry_allowed_length: int | None = Field(default=None, ge=0, le=20)
    xtc_threshold: float | None = Field(default=None, ge=0, le=1)
    xtc_probability: float | None = Field(default=None, ge=0, le=1)
    banned_tokens: str | None = Field(default=None, max_length=2000)
    stop_strings: str | None = Field(default=None, max_length=2000)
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
    lorebook_use_group_scoring: bool | None = None
    active_preset_id: str | None = Field(default=None, max_length=128)
    lorebook_vector_enabled: bool | None = None
    lorebook_vector_top_k: int | None = Field(default=None, ge=1, le=20)
    lorebook_vector_threshold: float | None = Field(default=None, ge=0.05, le=0.99)
    auto_summarize_enabled: bool | None = None
    auto_summarize_every: int | None = Field(default=None, ge=4, le=200)
    summary_prompt: str | None = Field(default=None, max_length=4000)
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
    share_active_window: bool | None = None
    avatar_pack_id: str | None = Field(default=None, min_length=1, max_length=120)
    voice_enabled: bool | None = None
    tts_provider: Literal["edge", "kokoro", "elevenlabs", "gpt_sovits", "local"] | None = None
    tts_voice: str | None = Field(default=None, max_length=200)
    local_tts_model_id: str | None = Field(default=None, max_length=128)
    local_tts_speed: float | None = Field(default=None, ge=0.5, le=2.0)
    kokoro_url: str | None = Field(default=None, max_length=2000, pattern=r"^(https?://\S+)?$")
    kokoro_voice: str | None = Field(default=None, max_length=200)
    elevenlabs_api_key: str | None = Field(default=None, max_length=4000)
    elevenlabs_voice_id: str | None = Field(default=None, max_length=200)
    elevenlabs_model_id: str | None = Field(default=None, max_length=200)
    gpt_sovits_url: str | None = Field(default=None, max_length=2000, pattern=r"^(https?://\S+)?$")
    gpt_sovits_ref_audio: str | None = Field(default=None, max_length=2000)
    gpt_sovits_prompt_text: str | None = Field(default=None, max_length=2000)
    gpt_sovits_lang: str | None = Field(default=None, max_length=40)
    audio_input_device: str | None = Field(default=None, max_length=250)
    audio_output_device: str | None = Field(default=None, max_length=250)
    pc_control_enabled: bool | None = None
    legacy_persona_enabled: bool | None = None
    gemini_api_key: str | None = Field(default=None, max_length=4000)
    live_model: str | None = Field(default=None, min_length=1, max_length=250)
    live_profile_id: str | None = Field(default=None, max_length=64)
    live_voice: str | None = Field(default=None, min_length=1, max_length=100)
    live_auto_start: bool | None = None
    live_continuous_screen: bool | None = None
    live_continuous_pc_audio: bool | None = None
    heartbeat_enabled: bool | None = None
    heartbeat_quiet_start: int | None = Field(default=None, ge=0, le=23)
    heartbeat_quiet_end: int | None = Field(default=None, ge=0, le=23)
    heartbeat_allow_chat: bool | None = None
    agent_tool_instructions: bool | None = None
    agent_max_steps: int | None = Field(default=None, ge=1, le=50)
    openclaw_enabled: bool | None = None
    openclaw_url: str | None = Field(default=None, max_length=2000, pattern=r"^(https?://\S+)?$")
    openclaw_token: str | None = Field(default=None, max_length=4000)
    openclaw_model: str | None = Field(default=None, min_length=1, max_length=250)
    openclaw_require_approval: bool | None = None
    openclaw_timeout_sec: int | None = Field(default=None, ge=60, le=3600)
    memory_enabled: bool | None = None
    memory_top_k: int | None = Field(default=None, ge=1, le=20)
    memory_embedding_model: str | None = Field(default=None, max_length=250)
    databank_enabled: bool | None = None
    databank_top_k: int | None = Field(default=None, ge=1, le=12)
    image_provider: Literal["pollinations", "a1111", "comfyui", "sd_cpp", "openai"] | None = None
    image_url: str | None = Field(default=None, max_length=2000)
    image_api_key: str | None = Field(default=None, max_length=4000)
    image_model: str | None = Field(default=None, max_length=500)
    image_negative_prompt: str | None = Field(default=None, max_length=2000)
    image_prompt_prefix: str | None = Field(default=None, max_length=1000)
    image_prompt_suffix: str | None = Field(default=None, max_length=1000)
    image_width: int | None = Field(default=None, ge=256, le=2048)
    image_height: int | None = Field(default=None, ge=256, le=2048)
    image_steps: int | None = Field(default=None, ge=1, le=100)
    image_cfg: float | None = Field(default=None, ge=0, le=30)
    image_sampler: str | None = Field(default=None, max_length=120)
    image_seed: int | None = Field(default=None, ge=-1, le=2147483647)
    image_comfy_workflow_json: str | None = Field(default=None, max_length=200000)
    image_sd_cpp_args: str | None = Field(default=None, max_length=2000)
    image_fallback_free: bool | None = None
    vision_mode: Literal["auto", "native", "caption"] | None = None
    vision_model: str | None = Field(default=None, max_length=250)
    vision_api_base: str | None = Field(default=None, max_length=2000, pattern=r"^(https?://\S+)?$")
    vision_api_key: str | None = Field(default=None, max_length=4000)
    vision_prompt: str | None = Field(default=None, max_length=2000)
    vision_max_edge: int | None = Field(default=None, ge=256, le=2048)
    vision_max_images: int | None = Field(default=None, ge=1, le=12)
    vision_fallback_free: bool | None = None
    translate_provider: Literal["llm", "libretranslate", "deepl"] | None = None
    translate_url: str | None = Field(default=None, max_length=2000, pattern=r"^(https?://\S+)?$")
    translate_api_key: str | None = Field(default=None, max_length=4000)
    translate_target_lang: str | None = Field(default=None, max_length=24)
    ui_language: str | None = Field(default=None, max_length=16)
    active_theme_id: str | None = Field(default=None, max_length=128)
    theme_custom_css_enabled: bool | None = None


class CompanionControl(BaseModel):
    action: Literal["start_live", "start_gemini", "start_live_full", "stop_live", "ptt_start", "ptt_stop", "mic_start", "mic_stop", "install_whisper", "check_screen", "share_screen", "listen_pc", "stop_screen", "stop_pc", "web_start", "web_login", "web_finish", "web_stop", "pat", "poke", "grab", "stop_speaking"]
    text: str = Field(default="", max_length=2000)
    chat_id: str | None = Field(default=None, min_length=1, max_length=128)


class ApprovalDecision(BaseModel):
    call_id: str = Field(min_length=1, max_length=128)
    allow: bool
    grant_scope_sec: int = Field(default=0, ge=0, le=1800)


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
    "AgentOpenClawRun",
    "PresetImport",
    "PresetExport",
    "PresetSave",
    "PresetRef",
    "ThemeImport",
    "ThemeSave",
    "ThemeRef",
    "ThemeExport",
    "ChatSummarySet",
    "MemorySearch",
    "MemoryList",
    "MemoryDelete",
    "MemoryReindex",
    "BackendListModels",
    "ModelPresetApply",
    "RegexSave",
    "RegexRef",
    "QuickReplySave",
    "QuickReplyRef",
    "ScriptRun",
    "GroupSave",
    "GroupRef",
    "GroupTrigger",
    "DataBankUpload",
    "DataBankRef",
    "DataBankSearch",
    "AttachmentRef",
    "ImageGenerate",
    "ImageListModels",
    "VisionCaption",
    "TranslateRequest",
    "TtsModelRegisterPath",
    "TtsModelRef",
    "TtsModelTest",
    "S2sModelRegister",
    "S2sModelRef",
    "SongCoverModelRegister",
    "SongCoverModelRef",
    "SongCoverTrackRef",
    "SongCoverPing",
    "SingAlongStart",
    "SettingsUpdate",
]
