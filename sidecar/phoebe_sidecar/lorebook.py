"""Pure SillyTavern-compatible Lorebook / World Info evaluator.

Implements public World Info activation, secondary-key logic, bounded regex,
recursion, timed effects (sticky/cooldown/delay), probability rolls, exact ``>=``
token budget boundary, and multi-position injection without touching I/O or UI.
"""

from __future__ import annotations

import random
import re
from dataclasses import dataclass, field
from enum import IntEnum
from typing import Any

from .tokenizer import count_tokens


class Logic(IntEnum):
    AND_ANY = 0
    NOT_ALL = 1
    NOT_ANY = 2
    AND_ALL = 3


class Position(IntEnum):
    BEFORE_CHAR = 0
    AFTER_CHAR = 1
    AN_TOP = 2
    AN_BOTTOM = 3
    AT_DEPTH = 4
    EM_TOP = 5
    EM_BOTTOM = 6
    OUTLET = 7


ROLE_MAP: dict[int | str, str] = {
    0: "system",
    1: "user",
    2: "assistant",
    "system": "system",
    "user": "user",
    "assistant": "assistant",
}

_POSITION_STR_MAP: dict[str, Position] = {
    "before_char": Position.BEFORE_CHAR,
    "before": Position.BEFORE_CHAR,
    "after_char": Position.AFTER_CHAR,
    "after": Position.AFTER_CHAR,
    "an_top": Position.AN_TOP,
    "antop": Position.AN_TOP,
    "an_bottom": Position.AN_BOTTOM,
    "anbottom": Position.AN_BOTTOM,
    "at_depth": Position.AT_DEPTH,
    "atdepth": Position.AT_DEPTH,
    "em_top": Position.EM_TOP,
    "emtop": Position.EM_TOP,
    "em_bottom": Position.EM_BOTTOM,
    "embottom": Position.EM_BOTTOM,
    "outlet": Position.OUTLET,
}

_REGEX_KEY_RE = re.compile(r"^/(.*)/([gimsuy]*)$", re.DOTALL)
_MAX_REGEX_LEN = 500
_MAX_SCAN_CHARS = 50_000


def _cosine_sim(a: list[float], b: list[float]) -> float:
    if not a or not b or len(a) != len(b):
        return 0.0
    return sum(x * y for x, y in zip(a, b))


def _estimate_tokens(text: str, model: str = "") -> int:
    if not text:
        return 0
    return count_tokens(text, model)


def _to_bool_or_none(value: Any) -> bool | None:
    if value is None:
        return None
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        low = value.strip().lower()
        if low in ("true", "1", "yes"):
            return True
        if low in ("false", "0", "no"):
            return False
    return bool(value)


def _to_int(value: Any, default: int = 0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _to_float(value: Any, default: float = 100.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _parse_position(raw: Any, ext: dict[str, Any]) -> Position:
    ext_pos = ext.get("position")
    if isinstance(ext_pos, int) and 0 <= ext_pos <= 7:
        return Position(ext_pos)
    if isinstance(raw, int) and 0 <= raw <= 7:
        return Position(raw)
    if isinstance(raw, str):
        key = raw.strip().lower()
        if key in _POSITION_STR_MAP:
            return _POSITION_STR_MAP[key]
        if key.isdigit() and 0 <= int(key) <= 7:
            return Position(int(key))
    return Position.BEFORE_CHAR


@dataclass
class LoreEntry:
    uid: str
    world: str = ""
    keys: list[str] = field(default_factory=list)
    secondary_keys: list[str] = field(default_factory=list)
    content: str = ""
    comment: str = ""
    enabled: bool = True
    constant: bool = False
    selective: bool = True
    selective_logic: Logic = Logic.AND_ANY
    order: int = 100
    position: Position = Position.BEFORE_CHAR
    depth: int = 4
    role: str = "system"
    outlet_name: str = ""
    use_regex: bool = False
    scan_depth: int | None = None
    case_sensitive: bool | None = None
    match_whole_words: bool | None = None
    probability: float = 100.0
    use_probability: bool = True
    ignore_budget: bool = False
    prevent_recursion: bool = False
    exclude_recursion: bool = False
    delay_until_recursion: int = 0
    sticky: int = 0
    cooldown: int = 0
    delay: int = 0
    match_persona_description: bool = False
    match_char_description: bool = False
    match_char_personality: bool = False
    match_char_depth_prompt: bool = False
    match_scenario: bool = False
    match_creator_notes: bool = False
    group: str = ""
    group_override: bool = False
    group_weight: int = 100
    use_group_scoring: bool | None = None

    @property
    def key_id(self) -> str:
        return f"{self.world}:{self.uid}"


@dataclass
class ScanContext:
    """Inputs for evaluating one or more lorebooks for a single turn."""

    chat_messages: list[str] = field(default_factory=list)  # oldest-first
    global_scan_depth: int = 4
    budget_tokens: int = 1024
    recursive: bool = True
    max_recursion_steps: int = 5
    case_sensitive: bool = False
    match_whole_words: bool = False
    use_group_scoring: bool = False
    model: str = ""
    persona_description: str = ""
    char_description: str = ""
    char_personality: str = ""
    char_depth_prompt: str = ""
    scenario: str = ""
    creator_notes: str = ""
    timed_state: dict[str, dict[str, int]] = field(default_factory=dict)
    turn_index: int | None = None
    rng: random.Random = field(default_factory=random.Random)
    macro_sub: Any = None  # optional Callable[[str], str]
    vector_enabled: bool = False
    vector_top_k: int = 3
    vector_threshold: float = 0.25
    embed_fn: Any = None  # optional Callable[[str], list[float]]


@dataclass
class EntryDecision:
    uid: str
    world: str
    comment: str
    position: str
    order: int
    tokens: int
    activated: bool
    reason: str
    matched_key: str = ""


@dataclass
class LoreResult:
    before_char: str = ""
    after_char: str = ""
    an_top: str = ""
    an_bottom: str = ""
    em_top: str = ""
    em_bottom: str = ""
    at_depth: list[tuple[int, str, str]] = field(default_factory=list)
    outlets: dict[str, str] = field(default_factory=dict)
    activated: list[EntryDecision] = field(default_factory=list)
    activated_content: list[tuple[str, str]] = field(default_factory=list)
    rejected: list[EntryDecision] = field(default_factory=list)
    tokens_used: int = 0
    budget_tokens: int = 0
    budget_overflowed: bool = False
    next_timed_state: dict[str, dict[str, int]] = field(default_factory=dict)

    def inspector_report(self) -> dict[str, Any]:
        return {
            "tokens_used": self.tokens_used,
            "budget_tokens": self.budget_tokens,
            "budget_overflowed": self.budget_overflowed,
            "activated": [vars(d) for d in self.activated],
            "rejected": [vars(d) for d in self.rejected],
        }


def normalize_book_entries(book: dict[str, Any] | None, world_name: str = "") -> list[LoreEntry]:
    """Convert a Character Card ``character_book`` or standalone ST World Info dict into ``LoreEntry`` objects."""
    if not isinstance(book, dict):
        return []
    raw_entries = book.get("entries")
    if isinstance(raw_entries, dict):
        iter_items = list(raw_entries.values())
    elif isinstance(raw_entries, list):
        iter_items = raw_entries
    else:
        return []

    wname = world_name or str(book.get("name") or "book")
    out: list[LoreEntry] = []
    for idx, raw in enumerate(iter_items):
        if not isinstance(raw, dict):
            continue
        ext = raw.get("extensions") if isinstance(raw.get("extensions"), dict) else {}

        uid = str(raw.get("uid") if raw.get("uid") is not None else raw.get("id", idx))
        keys_raw = raw.get("keys") if "keys" in raw else raw.get("key", [])
        if isinstance(keys_raw, str):
            keys = [k.strip() for k in keys_raw.split(",") if k.strip()]
        elif isinstance(keys_raw, list):
            keys = [str(k).strip() for k in keys_raw if str(k).strip()]
        else:
            keys = []

        sec_raw = raw.get("secondary_keys") if "secondary_keys" in raw else raw.get("keysecondary", [])
        if isinstance(sec_raw, str):
            secondary_keys = [k.strip() for k in sec_raw.split(",") if k.strip()]
        elif isinstance(sec_raw, list):
            secondary_keys = [str(k).strip() for k in sec_raw if str(k).strip()]
        else:
            secondary_keys = []

        # Disabled can be either `enabled: False` (V2 card) or `disable: True` (ST World Info)
        if "disable" in raw and "enabled" not in raw:
            enabled = not bool(raw.get("disable"))
        else:
            enabled = raw.get("enabled", True) is not False and not bool(raw.get("disable", False))

        logic_val = _to_int(
            raw.get("selectiveLogic", ext.get("selective_logic", Logic.AND_ANY)),
            Logic.AND_ANY,
        )
        logic = Logic(logic_val) if logic_val in (0, 1, 2, 3) else Logic.AND_ANY

        order = _to_int(raw.get("insertion_order", raw.get("order", 100)), 100)
        position = _parse_position(raw.get("position"), ext)
        depth = max(0, _to_int(raw.get("depth", ext.get("depth", 4)), 4))
        role_raw = raw.get("role", ext.get("role", 0))
        role = ROLE_MAP.get(role_raw, "system")

        prob_raw = raw.get("probability", ext.get("probability", 100.0))
        probability = max(0.0, min(100.0, _to_float(prob_raw, 100.0)))
        use_prob = raw.get("useProbability", ext.get("use_probability", True)) is not False

        delay_rec_raw = raw.get("delayUntilRecursion", ext.get("delay_until_recursion", 0))
        if isinstance(delay_rec_raw, bool):
            delay_until_rec = 1 if delay_rec_raw else 0
        else:
            delay_until_rec = max(0, _to_int(delay_rec_raw, 0))

        scan_depth_raw = raw.get("scanDepth", ext.get("scan_depth"))
        scan_depth = max(0, _to_int(scan_depth_raw, 0)) if scan_depth_raw is not None else None

        selective = bool(raw.get("selective", True)) if secondary_keys else bool(raw.get("selective", False))

        out.append(
            LoreEntry(
                uid=uid,
                world=wname,
                keys=keys,
                secondary_keys=secondary_keys,
                content=str(raw.get("content") or ""),
                comment=str(raw.get("comment") or raw.get("name") or ""),
                enabled=enabled,
                constant=bool(raw.get("constant", False)),
                selective=selective,
                selective_logic=logic,
                order=order,
                position=position,
                depth=depth,
                role=role,
                outlet_name=str(raw.get("outletName") or ext.get("outlet_name") or ""),
                use_regex=bool(raw.get("use_regex", False)),
                scan_depth=scan_depth,
                case_sensitive=_to_bool_or_none(raw.get("caseSensitive", ext.get("case_sensitive"))),
                match_whole_words=_to_bool_or_none(raw.get("matchWholeWords", ext.get("match_whole_words"))),
                probability=probability,
                use_probability=use_prob,
                ignore_budget=bool(raw.get("ignoreBudget", ext.get("ignore_budget", False))),
                prevent_recursion=bool(raw.get("preventRecursion", ext.get("prevent_recursion", False))),
                exclude_recursion=bool(raw.get("excludeRecursion", ext.get("exclude_recursion", False))),
                delay_until_recursion=delay_until_rec,
                sticky=max(0, _to_int(raw.get("sticky", ext.get("sticky", 0)), 0)),
                cooldown=max(0, _to_int(raw.get("cooldown", ext.get("cooldown", 0)), 0)),
                delay=max(0, _to_int(raw.get("delay", ext.get("delay", 0)), 0)),
                match_persona_description=bool(
                    raw.get("matchPersonaDescription", ext.get("match_persona_description", False))
                ),
                match_char_description=bool(
                    raw.get("matchCharacterDescription", ext.get("match_character_description", False))
                ),
                match_char_personality=bool(
                    raw.get("matchCharacterPersonality", ext.get("match_character_personality", False))
                ),
                match_char_depth_prompt=bool(
                    raw.get("matchCharacterDepthPrompt", ext.get("match_character_depth_prompt", False))
                ),
                match_scenario=bool(raw.get("matchScenario", ext.get("match_scenario", False))),
                match_creator_notes=bool(raw.get("matchCreatorNotes", ext.get("match_creator_notes", False))),
                group=str(raw.get("group") or ext.get("group") or "").strip(),
                group_override=bool(raw.get("groupOverride", ext.get("group_override", False))),
                group_weight=max(1, _to_int(raw.get("groupWeight", ext.get("group_weight", 100)), 100)),
                use_group_scoring=_to_bool_or_none(raw.get("useGroupScoring", ext.get("use_group_scoring"))),
            )
        )
    return out


def _match_key(haystack: str, key: str, entry: LoreEntry, ctx: ScanContext) -> tuple[bool, str | None]:
    """Return ``(matched, error_reason)`` for a single keyword or bounded regex."""
    if not key or not haystack:
        return False, None
    text = haystack[-_MAX_SCAN_CHARS:] if len(haystack) > _MAX_SCAN_CHARS else haystack
    case_sensitive = entry.case_sensitive if entry.case_sensitive is not None else ctx.case_sensitive
    whole_word = entry.match_whole_words if entry.match_whole_words is not None else ctx.match_whole_words

    regex_match = _REGEX_KEY_RE.match(key)
    if regex_match or entry.use_regex:
        if regex_match:
            pattern, flag_str = regex_match.group(1), regex_match.group(2)
            flags = 0
            if "i" in flag_str:
                flags |= re.IGNORECASE
            if "m" in flag_str:
                flags |= re.MULTILINE
            if "s" in flag_str:
                flags |= re.DOTALL
        else:
            pattern = key
            flags = 0 if case_sensitive else re.IGNORECASE

        if len(pattern) > _MAX_REGEX_LEN:
            return False, "regex_too_long"
        try:
            compiled = re.compile(pattern, flags)
            return bool(compiled.search(text)), None
        except re.error:
            return False, "invalid_regex"

    # Plain literal keyword
    escaped = re.escape(key)
    if whole_word:
        prefix = r"(?<!\w)" if re.match(r"^\w", key) else ""
        suffix = r"(?!\w)" if re.search(r"\w$", key) else ""
        pattern = f"{prefix}{escaped}{suffix}"
    else:
        pattern = escaped
    flags = 0 if case_sensitive else re.IGNORECASE
    return bool(re.search(pattern, text, flags)), None


def _build_scan_text(entry: LoreEntry, ctx: ScanContext, recursion_buffer: list[str]) -> str:
    depth = entry.scan_depth if entry.scan_depth is not None else ctx.global_scan_depth
    parts: list[str] = []
    if depth > 0 and ctx.chat_messages:
        parts.extend(ctx.chat_messages[-depth:])
    if entry.match_persona_description and ctx.persona_description:
        parts.append(ctx.persona_description)
    if entry.match_char_description and ctx.char_description:
        parts.append(ctx.char_description)
    if entry.match_char_personality and ctx.char_personality:
        parts.append(ctx.char_personality)
    if entry.match_char_depth_prompt and ctx.char_depth_prompt:
        parts.append(ctx.char_depth_prompt)
    if entry.match_scenario and ctx.scenario:
        parts.append(ctx.scenario)
    if entry.match_creator_notes and ctx.creator_notes:
        parts.append(ctx.creator_notes)
    if recursion_buffer:
        parts.extend(recursion_buffer)
    return "\n".join(p for p in parts if p)


def _secondary_matches(
    entry: LoreEntry,
    haystack: str,
    ctx: ScanContext,
) -> tuple[bool, int, str | None]:
    sec_keys = [k for k in entry.secondary_keys if k]
    if not entry.selective or not sec_keys:
        return True, 0, None

    logic = entry.selective_logic
    any_match = False
    all_match = True
    sec_hits = 0
    for raw_k in sec_keys:
        k = ctx.macro_sub(raw_k) if ctx.macro_sub else raw_k
        matched, err = _match_key(haystack, k.strip(), entry, ctx)
        if err:
            return False, 0, err
        if matched:
            any_match = True
            sec_hits += 1
        else:
            all_match = False

    if logic == Logic.AND_ANY:
        return any_match, sec_hits, None
    if logic == Logic.NOT_ALL:
        return (not all_match), sec_hits, None
    if logic == Logic.NOT_ANY:
        return (not any_match), sec_hits, None
    if logic == Logic.AND_ALL:
        return all_match, sec_hits, None
    return False, 0, None


def _entry_groups(entry: LoreEntry) -> list[str]:
    if not entry.group:
        return []
    return [g.strip() for g in re.split(r"[,;\s]+", entry.group) if g.strip()]


def _pick_group_winner(
    members: list[tuple[int, LoreEntry, bool, str, str, int]],
    ctx: ScanContext,
) -> tuple[int, LoreEntry, bool, str, str, int]:
    """Select one winner among competing entries sharing an inclusion group."""
    sticky_or_const = [m for m in members if m[2] or m[1].constant]
    if sticky_or_const:
        sticky_or_const.sort(key=lambda m: (-int(m[2]), -m[1].order, m[0]))
        return sticky_or_const[0]

    overrides = [m for m in members if m[1].group_override]
    if overrides:
        overrides.sort(key=lambda m: (-m[1].order, -m[1].group_weight, m[0]))
        return overrides[0]

    use_scoring = any(
        (m[1].use_group_scoring if m[1].use_group_scoring is not None else ctx.use_group_scoring)
        for m in members
    )
    if use_scoring:
        scored = sorted(members, key=lambda m: (-m[5], -m[1].group_weight, -m[1].order, m[0]))
        return scored[0]

    weights = [max(1, m[1].group_weight) for m in members]
    total_w = sum(weights)
    roll = ctx.rng.random() * total_w
    acc = 0.0
    for item, w in zip(members, weights):
        acc += w
        if roll <= acc:
            return item
    return members[-1]


def evaluate_lorebooks(entries: list[LoreEntry], ctx: ScanContext) -> LoreResult:
    """Evaluate all ``entries`` against ``ctx`` and return bucketed content + audit trace."""
    turn = ctx.turn_index if ctx.turn_index is not None else len(ctx.chat_messages)
    next_timed: dict[str, dict[str, int]] = {
        k: dict(v) for k, v in (ctx.timed_state or {}).items() if isinstance(v, dict)
    }

    # Prune expired timed effects for cleanliness while checking current turn
    def _is_sticky(e: LoreEntry) -> bool:
        st = next_timed.get(e.key_id, {})
        return st.get("sticky_until", 0) > turn

    def _is_on_cooldown(e: LoreEntry) -> bool:
        st = next_timed.get(e.key_id, {})
        return not _is_sticky(e) and st.get("cooldown_until", 0) > turn

    indexed = list(enumerate(entries))
    sorted_entries = sorted(indexed, key=lambda pair: (-pair[1].order, pair[0]))

    activated_entries: list[tuple[LoreEntry, bool, str]] = []  # (entry, is_sticky, reason)
    activated_ids: set[str] = set()
    activated_groups: set[str] = set()
    rejected_map: dict[str, EntryDecision] = {}

    used_tokens = 0
    budget_overflowed = False
    recursion_buffer: list[str] = []

    max_steps = (1 + max(0, ctx.max_recursion_steps)) if ctx.recursive else 1

    for step in range(max_steps):
        if budget_overflowed and not any(
            e.ignore_budget and e.key_id not in activated_ids for _, e in sorted_entries
        ):
            break

        candidates: list[tuple[int, LoreEntry, bool, str, str, int]] = []
        for orig_idx, entry in sorted_entries:
            if entry.key_id in activated_ids:
                continue
            entry_groups = _entry_groups(entry)
            if entry_groups and any(g in activated_groups for g in entry_groups):
                rejected_map[entry.key_id] = EntryDecision(
                    entry.uid, entry.world, entry.comment, entry.position.name, entry.order, 0, False, "inclusion_group"
                )
                continue
            if not entry.enabled:
                rejected_map.setdefault(
                    entry.key_id,
                    EntryDecision(entry.uid, entry.world, entry.comment, entry.position.name, entry.order, 0, False, "disabled"),
                )
                continue

            sticky = _is_sticky(entry)
            if not sticky and entry.delay > 0 and turn < entry.delay:
                rejected_map[entry.key_id] = EntryDecision(
                    entry.uid, entry.world, entry.comment, entry.position.name, entry.order, 0, False, "delay"
                )
                continue
            if _is_on_cooldown(entry):
                rejected_map[entry.key_id] = EntryDecision(
                    entry.uid, entry.world, entry.comment, entry.position.name, entry.order, 0, False, "cooldown"
                )
                continue

            if step == 0 and entry.delay_until_recursion > 0 and not sticky:
                continue
            if step > 0 and entry.delay_until_recursion > step and not sticky:
                continue
            if step > 0 and entry.exclude_recursion and not sticky:
                continue

            if entry.constant:
                candidates.append((orig_idx, entry, sticky, "constant", "", 100))
                continue
            if sticky:
                candidates.append((orig_idx, entry, True, "sticky", "", 100))
                continue

            keys = [k for k in entry.keys if k]
            if not keys:
                continue

            haystack = _build_scan_text(entry, ctx, recursion_buffer)
            matched_primary = ""
            primary_hits = 0
            key_error: str | None = None
            for raw_k in keys:
                k = ctx.macro_sub(raw_k) if ctx.macro_sub else raw_k
                ok, err = _match_key(haystack, k.strip(), entry, ctx)
                if err:
                    key_error = err
                    break
                if ok:
                    if not matched_primary:
                        matched_primary = raw_k
                    primary_hits += 1

            if key_error:
                rejected_map[entry.key_id] = EntryDecision(
                    entry.uid, entry.world, entry.comment, entry.position.name, entry.order, 0, False, key_error
                )
                continue
            if not matched_primary:
                continue

            sec_ok, sec_hits, sec_err = _secondary_matches(entry, haystack, ctx)
            if sec_err:
                rejected_map[entry.key_id] = EntryDecision(
                    entry.uid, entry.world, entry.comment, entry.position.name, entry.order, 0, False, sec_err
                )
                continue
            if not sec_ok:
                rejected_map[entry.key_id] = EntryDecision(
                    entry.uid, entry.world, entry.comment, entry.position.name, entry.order, 0, False, "secondary_logic"
                )
                continue

            candidates.append((orig_idx, entry, False, "keyword", matched_primary, primary_hits + sec_hits))

        if not candidates:
            break

        # Probability rolls occur before inclusion-group competition unless sticky/constant
        rolled_candidates: list[tuple[int, LoreEntry, bool, str, str, int]] = []
        for item in candidates:
            _, entry, sticky, reason, matched_key, _score = item
            if entry.use_probability and entry.probability < 100.0 and not sticky:
                roll = ctx.rng.random() * 100.0
                if roll > entry.probability:
                    rejected_map[entry.key_id] = EntryDecision(
                        entry.uid, entry.world, entry.comment, entry.position.name, entry.order, 0, False, "probability", matched_key
                    )
                    continue
            rolled_candidates.append(item)

        if not rolled_candidates:
            break

        # Inclusion groups: among competing active candidates sharing a group token, pick one winner
        grouped: dict[str, list[tuple[int, LoreEntry, bool, str, str, int]]] = {}
        for item in rolled_candidates:
            for g in _entry_groups(item[1]):
                grouped.setdefault(g, []).append(item)

        group_losers: set[str] = set()
        for g, members in grouped.items():
            eligible = [m for m in members if m[1].key_id not in group_losers]
            if len(eligible) <= 1:
                continue
            winner = _pick_group_winner(eligible, ctx)
            for m in eligible:
                if m[1].key_id != winner[1].key_id:
                    group_losers.add(m[1].key_id)
                    rejected_map[m[1].key_id] = EntryDecision(
                        m[1].uid, m[1].world, m[1].comment, m[1].position.name, m[1].order, 0, False, "inclusion_group", m[4]
                    )

        filtered_candidates = [c for c in rolled_candidates if c[1].key_id not in group_losers]
        # Sticky entries always come before non-sticky entries, then order descending
        filtered_candidates.sort(key=lambda item: (-int(item[2]), -item[1].order, item[0]))
        ignores_budget_remaining = sum(1 for _, e, _, _, _, _ in filtered_candidates if e.ignore_budget)

        newly_activated_for_recursion: list[str] = []
        any_progress = False

        for _, entry, sticky, reason, matched_key, _score in filtered_candidates:
            if entry.ignore_budget:
                ignores_budget_remaining -= 1
            if budget_overflowed and not entry.ignore_budget:
                rejected_map[entry.key_id] = EntryDecision(
                    entry.uid, entry.world, entry.comment, entry.position.name, entry.order, 0, False, "budget"
                )
                if ignores_budget_remaining <= 0:
                    break
                continue

            content = ctx.macro_sub(entry.content) if ctx.macro_sub else entry.content
            toks = _estimate_tokens(content, ctx.model)

            # SillyTavern uses >= for exact budget boundary
            if ctx.budget_tokens > 0 and not entry.ignore_budget and (used_tokens + toks) >= ctx.budget_tokens:
                budget_overflowed = True
                rejected_map[entry.key_id] = EntryDecision(
                    entry.uid, entry.world, entry.comment, entry.position.name, entry.order, toks, False, "budget", matched_key
                )
                continue

            used_tokens += toks
            activated_ids.add(entry.key_id)
            for g in _entry_groups(entry):
                activated_groups.add(g)
            rejected_map.pop(entry.key_id, None)
            activated_entries.append((entry, sticky, reason))
            any_progress = True

            # Record timed effects for newly activated (non-already-sticky) entries
            if not sticky and (entry.sticky > 0 or entry.cooldown > 0):
                st = next_timed.setdefault(entry.key_id, {})
                if entry.sticky > 0:
                    st["sticky_until"] = turn + entry.sticky
                if entry.cooldown > 0:
                    st["cooldown_until"] = turn + entry.cooldown + max(0, entry.sticky)

            if not entry.prevent_recursion and content.strip():
                newly_activated_for_recursion.append(content)

        if not ctx.recursive or budget_overflowed or not newly_activated_for_recursion or not any_progress:
            break
        recursion_buffer.extend(newly_activated_for_recursion)

    # Vectorized semantic World Info activation (for entries not already triggered by keywords)
    if ctx.vector_enabled and ctx.chat_messages and not budget_overflowed:
        embed = ctx.embed_fn
        if embed is None:
            from .memory.embeddings import local_hash_embed

            embed = local_hash_embed
        query = "\n".join(ctx.chat_messages[-max(1, ctx.global_scan_depth) :]).strip()
        q_vec = embed(query) if query else []
        if q_vec:
            vec_candidates: list[tuple[float, int, LoreEntry]] = []
            for orig_idx, entry in sorted_entries:
                if entry.key_id in activated_ids or not entry.enabled or not entry.content.strip():
                    continue
                if entry.delay > 0 and turn < entry.delay:
                    continue
                if _is_on_cooldown(entry):
                    continue
                entry_groups = _entry_groups(entry)
                if entry_groups and any(g in activated_groups for g in entry_groups):
                    continue
                doc_text = f"{entry.comment} {' '.join(entry.keys)} {entry.content}".strip()
                score = _cosine_sim(q_vec, embed(doc_text))
                if score >= float(ctx.vector_threshold):
                    vec_candidates.append((score, orig_idx, entry))
            vec_candidates.sort(key=lambda item: (-item[0], -item[2].order, item[1]))
            for score, _orig_idx, entry in vec_candidates[: max(1, int(ctx.vector_top_k))]:
                entry_groups = _entry_groups(entry)
                if entry_groups and any(g in activated_groups for g in entry_groups):
                    continue
                content = ctx.macro_sub(entry.content) if ctx.macro_sub else entry.content
                toks = _estimate_tokens(content, ctx.model)
                if ctx.budget_tokens > 0 and not entry.ignore_budget and (used_tokens + toks) >= ctx.budget_tokens:
                    budget_overflowed = True
                    rejected_map[entry.key_id] = EntryDecision(
                        entry.uid, entry.world, entry.comment, entry.position.name, entry.order, toks, False, "budget", f"vector:{score:.2f}"
                    )
                    continue
                used_tokens += toks
                activated_ids.add(entry.key_id)
                for g in entry_groups:
                    activated_groups.add(g)
                rejected_map.pop(entry.key_id, None)
                activated_entries.append((entry, False, f"vector:{score:.2f}"))
                if entry.sticky > 0 or entry.cooldown > 0:
                    st = next_timed.setdefault(entry.key_id, {})
                    if entry.sticky > 0:
                        st["sticky_until"] = turn + entry.sticky
                    if entry.cooldown > 0:
                        st["cooldown_until"] = turn + entry.cooldown + max(0, entry.sticky)

    # Assemble bucketed outputs
    buckets: dict[Position, list[str]] = {p: [] for p in Position}
    at_depth: list[tuple[int, str, str]] = []
    outlets_map: dict[str, list[str]] = {}
    activated_decisions: list[EntryDecision] = []
    activated_content: list[tuple[str, str]] = []

    for entry, _sticky, reason in activated_entries:
        content = ctx.macro_sub(entry.content) if ctx.macro_sub else entry.content
        toks = _estimate_tokens(content, ctx.model)
        activated_decisions.append(
            EntryDecision(
                uid=entry.uid,
                world=entry.world,
                comment=entry.comment,
                position=entry.position.name,
                order=entry.order,
                tokens=toks,
                activated=True,
                reason=reason,
            )
        )
        if not content.strip():
            continue
        activated_content.append((entry.key_id, content))
        if entry.position == Position.AT_DEPTH:
            at_depth.append((entry.depth, entry.role, content))
        elif entry.position == Position.OUTLET and entry.outlet_name:
            outlets_map.setdefault(entry.outlet_name, []).append(content)
        else:
            buckets[entry.position].append(content)

    return LoreResult(
        before_char="\n".join(buckets[Position.BEFORE_CHAR]),
        after_char="\n".join(buckets[Position.AFTER_CHAR]),
        an_top="\n".join(buckets[Position.AN_TOP]),
        an_bottom="\n".join(buckets[Position.AN_BOTTOM]),
        em_top="\n".join(buckets[Position.EM_TOP]),
        em_bottom="\n".join(buckets[Position.EM_BOTTOM]),
        at_depth=at_depth,
        outlets={k: "\n".join(v) for k, v in outlets_map.items()},
        activated_content=activated_content,
        activated=activated_decisions,
        rejected=list(rejected_map.values()),
        tokens_used=used_tokens,
        budget_tokens=ctx.budget_tokens,
        budget_overflowed=budget_overflowed,
        next_timed_state=next_timed,
    )


__all__ = [
    "Logic",
    "Position",
    "ROLE_MAP",
    "LoreEntry",
    "ScanContext",
    "EntryDecision",
    "LoreResult",
    "normalize_book_entries",
    "evaluate_lorebooks",
]
