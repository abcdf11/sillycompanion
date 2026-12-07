"""SillyTavern Chat Completion preset import/export helpers."""

from __future__ import annotations

import copy
from typing import Any

from .prompt import DEFAULT_MAIN_PROMPT, DEFAULT_PROMPT_BLOCKS

_ST_BASE_IDENTIFIERS = {b["identifier"] for b in DEFAULT_PROMPT_BLOCKS}
_ST_ROLE_VALUES = ("system", "user", "assistant")

PRESET_SETTING_KEYS: tuple[str, ...] = (
    "api_mode",
    "instruct_template",
    "temperature",
    "top_p",
    "min_p",
    "top_k",
    "repetition_penalty",
    "typical_p",
    "top_a",
    "tfs",
    "smoothing_factor",
    "mirostat_mode",
    "mirostat_tau",
    "mirostat_eta",
    "dry_multiplier",
    "dry_base",
    "dry_allowed_length",
    "xtc_threshold",
    "xtc_probability",
    "banned_tokens",
    "stop_strings",
    "frequency_penalty",
    "presence_penalty",
    "max_tokens",
    "max_history_messages",
    "context_limit",
    "prompt_blocks",
    "main_prompt",
    "jailbreak_prompt",
    "nsfw_prompt",
    "prefer_character_prompt",
    "prefer_character_jailbreak",
    "authors_note",
    "authors_note_depth",
    "authors_note_role",
)


def extract_preset_settings(settings: dict[str, Any]) -> dict[str, Any]:
    """Snapshot non-secret sampler, instruct, context, and prompt-block settings for preset storage."""
    out: dict[str, Any] = {}
    for key in PRESET_SETTING_KEYS:
        if key in settings:
            out[key] = copy.deepcopy(settings[key])
    return out


def _clamp_float(value: Any, low: float, high: float, default: float) -> float:
    try:
        v = float(value)
    except (TypeError, ValueError):
        return default
    return max(low, min(high, v))


def _clamp_int(value: Any, low: int, high: int, default: int) -> int:
    try:
        v = int(value)
    except (TypeError, ValueError):
        return default
    return max(low, min(high, v))


def import_st_preset(raw: dict[str, Any]) -> dict[str, Any]:
    """Convert a SillyTavern OpenAI/Chat Completion preset JSON to a SettingsPatch dict."""
    if not isinstance(raw, dict):
        raise ValueError("Preset file must be a JSON object.")

    patch: dict[str, Any] = {}

    if "temperature" in raw:
        patch["temperature"] = _clamp_float(raw["temperature"], 0.0, 2.0, 0.9)
    if "top_p" in raw:
        patch["top_p"] = _clamp_float(raw["top_p"], 0.0, 1.0, 1.0)
    if "min_p" in raw:
        patch["min_p"] = _clamp_float(raw["min_p"], 0.0, 1.0, 0.0)
    if "top_k" in raw:
        patch["top_k"] = _clamp_int(raw["top_k"], 0, 1000, 0)
    if "repetition_penalty" in raw:
        patch["repetition_penalty"] = _clamp_float(raw["repetition_penalty"], 0.01, 2.0, 1.0)
    if "frequency_penalty" in raw:
        patch["frequency_penalty"] = _clamp_float(raw["frequency_penalty"], -2.0, 2.0, 0.0)
    if "presence_penalty" in raw:
        patch["presence_penalty"] = _clamp_float(raw["presence_penalty"], -2.0, 2.0, 0.0)
    if "openai_max_tokens" in raw:
        patch["max_tokens"] = _clamp_int(raw["openai_max_tokens"], 1, 32768, 400)
    elif "max_tokens" in raw:
        patch["max_tokens"] = _clamp_int(raw["max_tokens"], 1, 32768, 400)
    if "openai_max_context" in raw:
        patch["context_limit"] = _clamp_int(raw["openai_max_context"], 0, 2000000, 8192)
    elif "context_limit" in raw:
        patch["context_limit"] = _clamp_int(raw["context_limit"], 0, 2000000, 8192)

    prompts_raw = raw.get("prompts")
    if isinstance(prompts_raw, list):
        by_ident: dict[str, dict[str, Any]] = {}
        for item in prompts_raw:
            if not isinstance(item, dict):
                continue
            ident = str(item.get("identifier") or item.get("id") or "").strip()
            if not ident:
                continue
            by_ident[ident] = item

        order_list: list[tuple[str, bool]] = []
        raw_order = raw.get("prompt_order")
        if isinstance(raw_order, list) and raw_order:
            selected = None
            for entry in raw_order:
                if isinstance(entry, dict) and entry.get("character_id") in (100001, "100001"):
                    selected = entry.get("order")
                    break
            if selected is None:
                first = raw_order[0]
                if isinstance(first, dict) and isinstance(first.get("order"), list):
                    selected = first["order"]
            if isinstance(selected, list):
                for entry in selected:
                    if isinstance(entry, dict) and entry.get("identifier"):
                        order_list.append((str(entry["identifier"]), bool(entry.get("enabled", True))))

        if not order_list:
            for item in prompts_raw:
                if isinstance(item, dict) and item.get("identifier"):
                    ident = str(item["identifier"])
                    order_list.append((ident, bool(item.get("enabled", True))))

        seen: set[str] = set()
        blocks: list[dict[str, Any]] = []
        default_lookup = {b["identifier"]: b for b in DEFAULT_PROMPT_BLOCKS}

        for ident, enabled in order_list:
            if ident in seen:
                continue
            seen.add(ident)
            src = by_ident.get(ident, {})
            role = src.get("role")
            if role not in _ST_ROLE_VALUES:
                role = (default_lookup.get(ident) or {}).get("role", "system")
            content = str(src.get("content") or "")
            name = str(src.get("name") or (default_lookup.get(ident) or {}).get("name") or ident)
            origin = "preset" if ident in _ST_BASE_IDENTIFIERS else "custom"
            blocks.append(
                {
                    "id": ident,
                    "identifier": ident,
                    "name": name,
                    "role": role,
                    "content": content,
                    "enabled": enabled,
                    "origin": origin,
                }
            )

        # Ensure essential blocks exist if omitted
        for b in DEFAULT_PROMPT_BLOCKS:
            if b["identifier"] not in seen:
                blocks.append(copy.deepcopy(b))

        patch["prompt_blocks"] = blocks
        if "main" in by_ident and by_ident["main"].get("content") is not None:
            patch["main_prompt"] = str(by_ident["main"]["content"])
        if "nsfw" in by_ident and by_ident["nsfw"].get("content") is not None:
            patch["nsfw_prompt"] = str(by_ident["nsfw"]["content"])
        if "jailbreak" in by_ident and by_ident["jailbreak"].get("content") is not None:
            patch["jailbreak_prompt"] = str(by_ident["jailbreak"]["content"])

    return patch


def export_st_preset(settings: dict[str, Any], name: str = "SillyCompanion Preset") -> dict[str, Any]:
    """Export current SillyCompanion sampler & prompt settings as an ST Chat Completion preset JSON."""
    blocks = settings.get("prompt_blocks")
    if not isinstance(blocks, list) or not blocks:
        blocks = copy.deepcopy(DEFAULT_PROMPT_BLOCKS)

    prompts: list[dict[str, Any]] = []
    order: list[dict[str, Any]] = []
    seen: set[str] = set()

    for b in blocks:
        if not isinstance(b, dict):
            continue
        ident = str(b.get("identifier") or b.get("id") or "").strip()
        if not ident or ident in seen:
            continue
        seen.add(ident)
        content = str(b.get("content") or "")
        if ident == "main" and settings.get("main_prompt") and (not content or content == DEFAULT_MAIN_PROMPT):
            content = str(settings["main_prompt"])
        elif ident == "nsfw" and settings.get("nsfw_prompt") and not content:
            content = str(settings["nsfw_prompt"])
        elif ident == "jailbreak" and settings.get("jailbreak_prompt") and not content:
            content = str(settings["jailbreak_prompt"])

        role = b.get("role") if b.get("role") in _ST_ROLE_VALUES else "system"
        prompts.append(
            {
                "identifier": ident,
                "name": str(b.get("name") or ident),
                "system_prompt": ident in _ST_BASE_IDENTIFIERS,
                "role": role,
                "content": content,
                "marker": ident in ("worldInfoBefore", "worldInfoAfter", "personaDescription", "charDescription", "charPersonality", "scenario", "dialogueExamples", "chatHistory"),
                "injection_position": 0,
                "injection_depth": 4,
                "forbid_overrides": False,
            }
        )
        order.append({"identifier": ident, "enabled": b.get("enabled", True) is not False})

    return {
        "name": name,
        "temperature": float(settings.get("temperature", 0.9)),
        "top_p": float(settings.get("top_p", 1.0)),
        "min_p": float(settings.get("min_p", 0.0)),
        "top_k": int(settings.get("top_k", 0)),
        "repetition_penalty": float(settings.get("repetition_penalty", 1.0)),
        "frequency_penalty": float(settings.get("frequency_penalty", 0.0)),
        "presence_penalty": float(settings.get("presence_penalty", 0.0)),
        "openai_max_tokens": int(settings.get("max_tokens", 400)),
        "openai_max_context": int(settings.get("context_limit", 8192)),
        "prompts": prompts,
        "prompt_order": [{"character_id": 100001, "order": order}],
    }


__all__ = ["PRESET_SETTING_KEYS", "extract_preset_settings", "import_st_preset", "export_st_preset"]
