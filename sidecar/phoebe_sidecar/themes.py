"""Direct SillyTavern theme import, normalization, sanitization, and export.

SillyTavern themes are JSON objects storing 10 ``--SmartTheme*`` color values,
chat/avatar layout flags (``chat_display``, ``avatar_style``, ``font_scale``,
``blur_strength``, ``shadow_width``, ``chat_width``, ``noShadows``), and an
optional ``custom_css`` stylesheet. Unknown extension fields are preserved for
lossless export round-trips, while ``custom_css`` is sanitized against remote
data exfiltration and legacy script-injection constructs.
"""

from __future__ import annotations

import copy
import re
from typing import Any

DEFAULT_THEME_ID = "builtin-default"
MAX_CUSTOM_CSS_BYTES = 200_000

COLOR_KEYS: tuple[str, ...] = (
    "main_text_color",
    "italics_text_color",
    "underline_text_color",
    "quote_text_color",
    "blur_tint_color",
    "chat_tint_color",
    "user_mes_blur_tint_color",
    "bot_mes_blur_tint_color",
    "shadow_color",
    "border_color",
)

DEFAULT_THEME_DATA: dict[str, Any] = {
    "name": "SillyCompanion Default",
    # Minimal neutral greys with an AI purple accent (mirrors the Studio's built-in tokens)
    "main_text_color": "rgba(236, 236, 241, 1)",
    "italics_text_color": "rgba(196, 181, 253, 1)",
    "underline_text_color": "rgba(165, 243, 252, 1)",
    "quote_text_color": "rgba(167, 139, 250, 1)",
    "blur_tint_color": "rgba(19, 19, 22, 1)",
    "chat_tint_color": "rgba(11, 11, 14, 1)",
    "user_mes_blur_tint_color": "rgba(124, 58, 237, 1)",
    "bot_mes_blur_tint_color": "rgba(28, 28, 33, 1)",
    "shadow_color": "rgba(0, 0, 0, 0.45)",
    "border_color": "rgba(39, 39, 42, 1)",
    "blur_strength": 0,
    "shadow_width": 0,
    "font_scale": 1.0,
    "chat_width": 65,
    "chat_display": 1,
    "avatar_style": 3,
    "fast_ui_mode": False,
    "noShadows": True,
    "waifuMode": False,
    "custom_css": "",
}

BUILTIN_THEMES: tuple[dict[str, Any], ...] = (
    {
        "id": DEFAULT_THEME_ID,
        "name": "SillyCompanion Default",
        "data": copy.deepcopy(DEFAULT_THEME_DATA),
    },
    {
        "id": "builtin-light",
        "name": "SillyCompanion Light",
        "data": {
            "name": "SillyCompanion Light",
            "main_text_color": "rgba(24, 24, 27, 1)",
            "italics_text_color": "rgba(109, 40, 217, 1)",
            "underline_text_color": "rgba(14, 116, 144, 1)",
            "quote_text_color": "rgba(124, 58, 237, 1)",
            "blur_tint_color": "rgba(255, 255, 255, 1)",
            "chat_tint_color": "rgba(250, 250, 250, 1)",
            "user_mes_blur_tint_color": "rgba(124, 58, 237, 1)",
            "bot_mes_blur_tint_color": "rgba(244, 244, 245, 1)",
            "shadow_color": "rgba(24, 24, 27, 0.08)",
            "border_color": "rgba(228, 228, 231, 1)",
            "blur_strength": 0,
            "shadow_width": 0,
            "font_scale": 1.0,
            "chat_width": 65,
            "chat_display": 1,
            "avatar_style": 3,
            "fast_ui_mode": False,
            "noShadows": True,
            "waifuMode": False,
            "custom_css": "",
        },
    },
    {
        "id": "builtin-dark-lite",
        "name": "Dark Lite (ST Classic)",
        "data": {
            "name": "Dark Lite (ST Classic)",
            "main_text_color": "rgba(220, 220, 210, 1)",
            "italics_text_color": "rgba(145, 145, 145, 1)",
            "underline_text_color": "rgba(188, 231, 207, 1)",
            "quote_text_color": "rgba(225, 138, 36, 1)",
            "blur_tint_color": "rgba(23, 23, 23, 1)",
            "chat_tint_color": "rgba(23, 23, 23, 1)",
            "user_mes_blur_tint_color": "rgba(30, 30, 30, 0.9)",
            "bot_mes_blur_tint_color": "rgba(30, 30, 30, 0.9)",
            "shadow_color": "rgba(0, 0, 0, 1)",
            "shadow_width": 2,
            "border_color": "rgba(55, 55, 55, 0.9)",
            "font_scale": 1.0,
            "blur_strength": 10,
            "fast_ui_mode": True,
            "waifuMode": False,
            "avatar_style": 0,
            "chat_display": 0,
            "noShadows": True,
            "chat_width": 55,
            "custom_css": "",
        },
    },
    {
        "id": "builtin-catppuccin-mocha",
        "name": "Catppuccin Mocha",
        "data": {
            "name": "Catppuccin Mocha",
            "main_text_color": "rgba(205, 214, 244, 1)",
            "italics_text_color": "rgba(166, 173, 200, 1)",
            "underline_text_color": "rgba(166, 227, 161, 1)",
            "quote_text_color": "rgba(250, 179, 135, 1)",
            "blur_tint_color": "rgba(24, 24, 37, 0.95)",
            "chat_tint_color": "rgba(30, 30, 46, 1)",
            "user_mes_blur_tint_color": "rgba(69, 71, 90, 0.55)",
            "bot_mes_blur_tint_color": "rgba(49, 50, 68, 0.72)",
            "shadow_color": "rgba(17, 17, 27, 0.75)",
            "border_color": "rgba(88, 91, 112, 0.75)",
            "blur_strength": 12,
            "shadow_width": 1,
            "font_scale": 1.0,
            "chat_width": 62,
            "chat_display": 1,
            "avatar_style": 3,
            "fast_ui_mode": False,
            "noShadows": False,
            "waifuMode": False,
            "custom_css": "",
        },
    },
    {
        "id": "builtin-nordic-slate",
        "name": "Nordic Slate",
        "data": {
            "name": "Nordic Slate",
            "main_text_color": "rgba(236, 239, 244, 1)",
            "italics_text_color": "rgba(136, 192, 208, 1)",
            "underline_text_color": "rgba(163, 190, 140, 1)",
            "quote_text_color": "rgba(235, 203, 139, 1)",
            "blur_tint_color": "rgba(46, 52, 64, 0.94)",
            "chat_tint_color": "rgba(36, 41, 51, 1)",
            "user_mes_blur_tint_color": "rgba(59, 66, 82, 0.72)",
            "bot_mes_blur_tint_color": "rgba(46, 52, 64, 0.8)",
            "shadow_color": "rgba(15, 19, 26, 0.7)",
            "border_color": "rgba(76, 86, 106, 0.85)",
            "blur_strength": 8,
            "shadow_width": 1,
            "font_scale": 1.0,
            "chat_width": 60,
            "chat_display": 0,
            "avatar_style": 3,
            "fast_ui_mode": False,
            "noShadows": False,
            "waifuMode": False,
            "custom_css": "",
        },
    },
    {
        "id": "builtin-sakura-glass",
        "name": "Sakura Glass",
        "data": {
            "name": "Sakura Glass",
            "main_text_color": "rgba(248, 236, 242, 1)",
            "italics_text_color": "rgba(244, 184, 210, 1)",
            "underline_text_color": "rgba(195, 232, 189, 1)",
            "quote_text_color": "rgba(255, 210, 165, 1)",
            "blur_tint_color": "rgba(34, 22, 32, 0.92)",
            "chat_tint_color": "rgba(26, 17, 25, 1)",
            "user_mes_blur_tint_color": "rgba(92, 54, 82, 0.42)",
            "bot_mes_blur_tint_color": "rgba(64, 38, 59, 0.56)",
            "shadow_color": "rgba(12, 4, 12, 0.72)",
            "border_color": "rgba(176, 114, 150, 0.48)",
            "blur_strength": 16,
            "shadow_width": 1,
            "font_scale": 1.0,
            "chat_width": 58,
            "chat_display": 1,
            "avatar_style": 0,
            "fast_ui_mode": False,
            "noShadows": False,
            "waifuMode": False,
            "custom_css": "",
        },
    },
)

_HEX_COLOR_RE = re.compile(r"^#(?:[0-9a-fA-F]{3,4}|[0-9a-fA-F]{6}|[0-9a-fA-F]{8})$")
_FUNC_COLOR_RE = re.compile(
    r"^(?:rgba?|hsla?)\(\s*[0-9.%\s,/deg+-]+\)$",
    re.IGNORECASE,
)
_KEYWORD_COLOR_RE = re.compile(r"^[a-zA-Z]{3,24}$")
_UNSAFE_COLOR_FRAG_RE = re.compile(r"(?:;|{|}|@|url\s*\(|expression\s*\(|javascript:|</)", re.IGNORECASE)

_CLOSE_STYLE_RE = re.compile(r"<\s*/\s*style", re.IGNORECASE)
_AT_IMPORT_RE = re.compile(r"@(?:import|charset)\b[^;{}]*(?:;|$)", re.IGNORECASE | re.MULTILINE)
_DANGEROUS_CSS_RE = re.compile(
    r"(?:expression\s*\([^)]*\)|javascript\s*:[^;\"'\)]*|vbscript\s*:[^;\"'\)]*|-moz-binding\s*:[^;{}]*|behavior\s*:[^;{}]*)",
    re.IGNORECASE,
)
_URL_CALL_RE = re.compile(r"url\(\s*(['\"]?)(.*?)\1\s*\)", re.IGNORECASE | re.DOTALL)
_SAFE_DATA_IMG_RE = re.compile(r"^data:image/(?:png|jpeg|jpg|webp|gif);base64,[A-Za-z0-9+/=\s]+$", re.IGNORECASE)
_LOOPBACK_URL_RE = re.compile(r"^https?://(?:127\.0\.0\.1|localhost)(?::\d+)?(?:/[^\s'\"()]*)?$", re.IGNORECASE)


def sanitize_css_color(value: Any, fallback: str) -> str:
    """Validate and return a safe CSS color token, or ``fallback``."""
    if not isinstance(value, str):
        return fallback
    cleaned = value.strip()
    if not cleaned or len(cleaned) > 96 or "\n" in cleaned or "\r" in cleaned:
        return fallback
    if _UNSAFE_COLOR_FRAG_RE.search(cleaned):
        return fallback
    if (
        cleaned.lower() == "transparent"
        or _HEX_COLOR_RE.match(cleaned)
        or _FUNC_COLOR_RE.match(cleaned)
        or _KEYWORD_COLOR_RE.match(cleaned)
    ):
        return cleaned
    return fallback


def sanitize_custom_css(css: Any) -> tuple[str, list[str]]:
    """Strip unsafe CSS constructs while keeping SillyTavern visual overrides intact."""
    if not isinstance(css, str) or not css:
        return "", []
    warnings: list[str] = []
    out = css.replace("\x00", "")
    if _CLOSE_STYLE_RE.search(out):
        out = _CLOSE_STYLE_RE.sub("", out)
        warnings.append("Removed closing </style sequence from custom CSS.")

    raw_bytes = out.encode("utf-8")
    if len(raw_bytes) > MAX_CUSTOM_CSS_BYTES:
        out = raw_bytes[:MAX_CUSTOM_CSS_BYTES].decode("utf-8", errors="ignore")
        warnings.append(f"Truncated custom CSS to {MAX_CUSTOM_CSS_BYTES // 1000} KB.")

    out, import_count = _AT_IMPORT_RE.subn("/* blocked external import */", out)
    if import_count:
        warnings.append(f"Blocked {import_count} external @import/@charset rule(s).")

    out, danger_count = _DANGEROUS_CSS_RE.subn("/* blocked unsafe rule */", out)
    if danger_count:
        warnings.append(f"Blocked {danger_count} script/legacy CSS construct(s).")

    blocked_urls = 0

    def _check_url(match: re.Match[str]) -> str:
        nonlocal blocked_urls
        target = match.group(2).strip()
        if not target or target.startswith("#"):
            return match.group(0)
        if _LOOPBACK_URL_RE.match(target) or _SAFE_DATA_IMG_RE.match(target):
            return match.group(0)
        blocked_urls += 1
        return "none"

    out = _URL_CALL_RE.sub(_check_url, out)
    if blocked_urls:
        warnings.append(f"Removed {blocked_urls} external or unsafe url(...) reference(s).")

    return out.strip(), warnings


def _clamp_float(value: Any, low: float, high: float, default: float) -> float:
    try:
        num = float(value)
    except (TypeError, ValueError):
        return default
    if num != num:  # NaN
        return default
    return max(low, min(high, num))


def _clamp_int(value: Any, low: int, high: int, default: int) -> int:
    try:
        num = int(round(float(value)))
    except (TypeError, ValueError):
        return default
    return max(low, min(high, num))


def _coerce_bool(value: Any, default: bool = False) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    if isinstance(value, str):
        low = value.strip().lower()
        if low in ("true", "1", "yes", "on"):
            return True
        if low in ("false", "0", "no", "off", ""):
            return False
    return default


def normalize_st_theme(raw: dict[str, Any], *, fallback_name: str = "Imported Theme") -> tuple[dict[str, Any], list[str]]:
    """Validate and normalize a SillyTavern theme JSON object, preserving unknown fields."""
    if not isinstance(raw, dict):
        raise ValueError("Theme JSON must be an object.")

    theme = copy.deepcopy(raw)
    name = str(theme.get("name") or fallback_name or "Imported Theme").strip()[:120] or "Imported Theme"
    theme["name"] = name

    for key in COLOR_KEYS:
        theme[key] = sanitize_css_color(theme.get(key), str(DEFAULT_THEME_DATA[key]))

    theme["blur_strength"] = _clamp_int(theme.get("blur_strength"), 0, 50, int(DEFAULT_THEME_DATA["blur_strength"]))
    theme["shadow_width"] = _clamp_int(theme.get("shadow_width"), 0, 20, int(DEFAULT_THEME_DATA["shadow_width"]))
    theme["font_scale"] = round(_clamp_float(theme.get("font_scale"), 0.5, 2.0, float(DEFAULT_THEME_DATA["font_scale"])), 3)
    theme["chat_width"] = _clamp_int(theme.get("chat_width"), 25, 100, int(DEFAULT_THEME_DATA["chat_width"]))
    theme["chat_display"] = _clamp_int(theme.get("chat_display"), 0, 2, int(DEFAULT_THEME_DATA["chat_display"]))
    theme["avatar_style"] = _clamp_int(theme.get("avatar_style"), 0, 3, int(DEFAULT_THEME_DATA["avatar_style"]))
    theme["fast_ui_mode"] = _coerce_bool(theme.get("fast_ui_mode"), bool(DEFAULT_THEME_DATA["fast_ui_mode"]))
    theme["noShadows"] = _coerce_bool(theme.get("noShadows"), bool(DEFAULT_THEME_DATA["noShadows"]))
    theme["waifuMode"] = _coerce_bool(theme.get("waifuMode"), bool(DEFAULT_THEME_DATA["waifuMode"]))

    clean_css, warnings = sanitize_custom_css(theme.get("custom_css"))
    theme["custom_css"] = clean_css
    return theme, warnings


def export_st_theme(theme_data: dict[str, Any], name: str | None = None) -> dict[str, Any]:
    """Export normalized theme JSON compatible with SillyTavern."""
    normalized, _ = normalize_st_theme(theme_data, fallback_name=name or "SillyCompanion Theme")
    if name:
        normalized["name"] = name.strip()[:120] or normalized["name"]
    return normalized


def list_builtin_themes() -> list[dict[str, Any]]:
    return [
        {
            "id": item["id"],
            "name": item["name"],
            "builtin": True,
            "data": copy.deepcopy(item["data"]),
            "warnings": [],
            "created_at": 0.0,
            "updated_at": 0.0,
        }
        for item in BUILTIN_THEMES
    ]


def get_builtin_theme(theme_id: str) -> dict[str, Any] | None:
    for item in BUILTIN_THEMES:
        if item["id"] == theme_id:
            return {
                "id": item["id"],
                "name": item["name"],
                "builtin": True,
                "data": copy.deepcopy(item["data"]),
                "warnings": [],
                "created_at": 0.0,
                "updated_at": 0.0,
            }
    return None


__all__ = [
    "BUILTIN_THEMES",
    "COLOR_KEYS",
    "DEFAULT_THEME_DATA",
    "DEFAULT_THEME_ID",
    "MAX_CUSTOM_CSS_BYTES",
    "export_st_theme",
    "get_builtin_theme",
    "list_builtin_themes",
    "normalize_st_theme",
    "sanitize_css_color",
    "sanitize_custom_css",
]
