"""Timed lip-sync viseme cues for 2D layered, Live2D, and VRM avatars."""

from __future__ import annotations

import re
from typing import Any

VISEME_SHAPES = ("sil", "aa", "ih", "ou", "ee", "oh")

_VOWEL_TO_VISEME = {
    "a": "aa",
    "e": "ee",
    "i": "ih",
    "y": "ih",
    "o": "oh",
    "u": "ou",
    "w": "ou",
    "q": "ou",
}


def _char_viseme(ch: str) -> str:
    low = (ch or "").lower()
    if not low or low.isspace() or low in ".,!?;:-'\"()[]":
        return "sil"
    if low in _VOWEL_TO_VISEME:
        return _VOWEL_TO_VISEME[low]
    if low in "mbp":
        return "sil"
    if low in "fv":
        return "ih"
    return "ih"


def clean_speech_text(text: str) -> str:
    text = re.sub(r"\[(?:EMOTION|ACTION):[^\]]+\]", "", text or "", flags=re.IGNORECASE)
    text = re.sub(r"[*_`~#>]+", "", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text


def estimate_timed_visemes(
    text: str,
    duration_sec: float,
    envelope: list[float] | None = None,
) -> list[dict[str, Any]]:
    """Build timed ``{t, viseme, weight}`` cues across ``duration_sec`` from text + RMS envelope."""
    clean = clean_speech_text(text)
    if duration_sec <= 0.02 or not clean:
        return []

    chars = list(clean)
    total = len(chars)
    cues: list[dict[str, Any]] = []
    last_viseme = ""
    step = duration_sec / max(1, total)

    for idx, ch in enumerate(chars):
        viseme = _char_viseme(ch)
        t = round(idx * step, 4)
        amp = 0.65
        if envelope:
            e_idx = min(len(envelope) - 1, max(0, int((idx / max(1, total)) * len(envelope))))
            amp = max(0.0, min(1.0, float(envelope[e_idx])))
        if viseme == "sil" or amp < 0.04:
            viseme = "sil"
            weight = 0.0
        else:
            weight = round(max(0.18, min(1.0, amp)), 3)
        if cues and viseme == last_viseme and abs(t - cues[-1]["t"]) < 0.045:
            continue
        cues.append({"t": t, "viseme": viseme, "weight": weight})
        last_viseme = viseme

    cues.append({"t": round(duration_sec, 4), "viseme": "sil", "weight": 0.0})
    return cues


def visemes_from_alignment(
    characters: list[str],
    starts: list[float],
    ends: list[float],
) -> list[dict[str, Any]]:
    """Convert ElevenLabs character timing alignment arrays into viseme cues."""
    cues: list[dict[str, Any]] = []
    n = min(len(characters), len(starts), len(ends))
    last_v = ""
    for i in range(n):
        v = _char_viseme(characters[i])
        t = round(float(starts[i]), 4)
        if v == last_v and cues and (t - cues[-1]["t"]) < 0.035:
            continue
        cues.append({"t": t, "viseme": v, "weight": 0.0 if v == "sil" else 0.78})
        last_v = v
    if n > 0:
        cues.append({"t": round(float(ends[n - 1]), 4), "viseme": "sil", "weight": 0.0})
    return cues


def sample_viseme(
    cues: list[dict[str, Any]],
    elapsed_sec: float,
    fallback_amp: float = 0.0,
) -> tuple[float, str]:
    """Sample ``(amplitude, viseme)`` at playback offset ``elapsed_sec``."""
    amp = max(0.0, min(1.0, float(fallback_amp)))
    if not cues:
        if amp < 0.05:
            return 0.0, "sil"
        return amp, "aa" if amp > 0.45 else "ih"

    lo, hi = 0, len(cues) - 1
    found = cues[0]
    while lo <= hi:
        mid = (lo + hi) // 2
        if cues[mid]["t"] <= elapsed_sec:
            found = cues[mid]
            lo = mid + 1
        else:
            hi = mid - 1
    vis = str(found.get("viseme") or "sil")
    if vis not in VISEME_SHAPES:
        vis = "sil"
    w = float(found.get("weight", 0.0))
    out_amp = max(amp, w) if vis != "sil" else min(amp, 0.08)
    return max(0.0, min(1.0, out_amp)), vis


__all__ = [
    "VISEME_SHAPES",
    "clean_speech_text",
    "estimate_timed_visemes",
    "visemes_from_alignment",
    "sample_viseme",
]
