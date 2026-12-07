"""Multi-character Group Chat speaker selection (natural, round-robin, pooled, manual)."""

from __future__ import annotations

import random
import re
from typing import Any


def pick_group_speaker(
    group: dict[str, Any],
    characters_by_id: dict[str, dict[str, Any]],
    *,
    last_text: str = "",
    last_speaker_id: str | None = None,
    rng: random.Random | None = None,
) -> str | None:
    """Pick the next unmuted character ID for a group chat turn."""
    members = [cid for cid in (group.get("member_ids") or []) if cid in characters_by_id]
    muted = set(group.get("muted_ids") or [])
    eligible = [cid for cid in members if cid not in muted]
    if not eligible:
        return None
    if len(eligible) == 1:
        return eligible[0]

    strategy = str(group.get("activation_strategy") or "natural").lower()
    allow_self = bool(group.get("allow_self_responses", False))
    pool = eligible if allow_self or last_speaker_id not in eligible else [c for c in eligible if c != last_speaker_id]
    if not pool:
        pool = eligible

    if strategy == "list":
        if last_speaker_id in eligible:
            idx = (eligible.index(last_speaker_id) + 1) % len(eligible)
            return eligible[idx]
        return eligible[0]

    rand = rng or random.Random()
    if strategy == "pooled":
        return rand.choice(pool)

    if strategy == "manual":
        return None

    # "natural": check @name or word-boundary mentions in last_text first, then talkativeness weights
    if last_text:
        for cid in pool:
            cname = str((characters_by_id[cid].get("data") or {}).get("name") or "").strip()
            if cname and re.search(rf"(?<!\w)@?{re.escape(cname)}(?!\w)", last_text, re.IGNORECASE):
                return cid

    weights: list[float] = []
    for cid in pool:
        ext = (characters_by_id[cid].get("data") or {}).get("extensions") or {}
        try:
            talk = float(ext.get("talkativeness", 0.5))
        except (TypeError, ValueError):
            talk = 0.5
        weights.append(max(0.05, min(1.0, talk)))

    total = sum(weights)
    roll = rand.random() * total
    acc = 0.0
    for cid, w in zip(pool, weights):
        acc += w
        if roll <= acc:
            return cid
    return pool[-1]


__all__ = ["pick_group_speaker"]
