"""SillyTavern-compatible Regex post-processing scripts."""

from __future__ import annotations

import re
from typing import Any

_REGEX_WRAPPER = re.compile(r"^/(.*)/([gimsuy]*)$", re.DOTALL)
_MAX_REGEX_LEN = 500
VALID_PLACEMENTS = ("user_input", "ai_output", "prompt")


def _compile_pattern(raw: str) -> re.Pattern[str] | None:
    text = (raw or "").strip()
    if not text or len(text) > _MAX_REGEX_LEN:
        return None
    m = _REGEX_WRAPPER.match(text)
    if m:
        pattern, flag_str = m.group(1), m.group(2)
        flags = 0
        if "i" in flag_str:
            flags |= re.IGNORECASE
        if "m" in flag_str:
            flags |= re.MULTILINE
        if "s" in flag_str:
            flags |= re.DOTALL
    else:
        pattern = text
        flags = re.MULTILINE
    if len(pattern) > _MAX_REGEX_LEN:
        return None
    try:
        return re.compile(pattern, flags)
    except re.error:
        return None


def normalize_regex_script(raw: dict[str, Any]) -> dict[str, Any]:
    """Normalize an imported ST regex JSON script into SillyCompanion's schema."""
    placements = raw.get("placement")
    mapped: list[str] = []
    if isinstance(placements, list):
        for p in placements:
            if p in (1, "1", "user_input", "user"):
                mapped.append("user_input")
            elif p in (2, "2", "ai_output", "assistant", "ai"):
                mapped.append("ai_output")
            elif p in (3, "3", "5", "6", "prompt", "slash"):
                mapped.append("prompt")
    if not mapped:
        mapped = ["ai_output"]
    return {
        "name": str(raw.get("scriptName") or raw.get("name") or "Regex Script")[:120],
        "enabled": not bool(raw.get("disabled", False)) if "disabled" in raw else bool(raw.get("enabled", True)),
        "find_regex": str(raw.get("findRegex") or raw.get("find_regex") or "")[:_MAX_REGEX_LEN],
        "replace_string": str(raw.get("replaceString") or raw.get("replace_string") or ""),
        "placement": list(dict.fromkeys(p for p in mapped if p in VALID_PLACEMENTS)),
        "min_depth": max(0, int(raw.get("minDepth") if raw.get("minDepth") is not None else raw.get("min_depth", 0) or 0)),
        "max_depth": max(0, int(raw.get("maxDepth") if raw.get("maxDepth") is not None else raw.get("max_depth", 0) or 0)),
        "trim_strings": [str(x) for x in (raw.get("trimStrings") or raw.get("trim_strings") or []) if str(x)],
    }


def apply_regex_scripts(
    text: str,
    scripts: list[dict[str, Any]],
    placement: str,
    *,
    depth: int = 0,
) -> str:
    """Apply all enabled regex scripts matching ``placement`` and ``depth`` cleanly."""
    if not text or not scripts:
        return text
    out = text
    for sc in scripts:
        if not sc.get("enabled", True):
            continue
        places = sc.get("placement") or []
        if placement not in places:
            continue
        min_d = int(sc.get("min_depth") or 0)
        max_d = int(sc.get("max_depth") or 0)
        if depth < min_d:
            continue
        if max_d > 0 and depth > max_d:
            continue
        pat = _compile_pattern(str(sc.get("find_regex") or ""))
        if pat is None:
            continue
        repl_tpl = str(sc.get("replace_string") or "")
        trims = [str(t) for t in (sc.get("trim_strings") or []) if str(t)]

        def _repl(m: re.Match[str]) -> str:
            matched = m.group(0)
            for t in trims:
                matched = matched.replace(t, "")
            res = repl_tpl.replace("{{match}}", matched)
            for idx, grp in enumerate(m.groups(), start=1):
                res = res.replace(f"${idx}", grp or "")
            return res

        try:
            out = pat.sub(_repl, out)
        except Exception:
            continue
    return out


__all__ = ["VALID_PLACEMENTS", "normalize_regex_script", "apply_regex_scripts"]
