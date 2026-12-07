"""SillyTavern-compatible prompt assembly for chat-completion APIs.

Matches SillyTavern's default Chat Completion prompt manager order and its card
overrides (``system_prompt`` replaces Main, ``post_history_instructions`` replaces the
post-history/jailbreak slot, both may use ``{{original}}``), its default Main Prompt,
``<START>``-separated example dialogue, and the common ``{{macro}}`` set.
Later milestones add lorebook (World Info) injection into the before/after slots and
Author's Note at depth; the slots already exist here so ordering never changes.
"""

from __future__ import annotations

import random
import re
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Callable, TYPE_CHECKING

from .macro_vars import MacroVariables, evaluate_variable_macro, pick
from .tokenizer import count_message_tokens, tokenizer_name

if TYPE_CHECKING:
    from .lorebook import LoreResult

DEFAULT_MAIN_PROMPT = "Write {{char}}'s next reply in a fictional chat between {{charIfNotGroup}} and {{user}}."
DEFAULT_NEW_CHAT = "[Start a new Chat]"
DEFAULT_NEW_EXAMPLE_CHAT = "[Example Chat]"

PHOEBE_TAG_INSTRUCTIONS = (
    "Begin every reply with exactly one emotion tag such as [EMOTION:HAPPY] chosen from "
    "NEUTRAL, HAPPY, SAD, ANGRY, SURPRISED, SMUG, THINKING, CHAOTIC, DEADPAN, SHY. You may add "
    "body-language tags like [ACTION:WAVE], [ACTION:NOD], [ACTION:JUMP] or [ACTION:SIT] where "
    "they fit. Tags are hidden from the user; never explain them."
)

DEFAULT_ORDER = (
    "main",
    "worldInfoBefore",
    "personaDescription",
    "charDescription",
    "charPersonality",
    "scenario",
    "enhanceDefinitions",
    "nsfw",
    "worldInfoAfter",
    "dialogueExamples",
    "chatHistory",
    "jailbreak",
)

DEFAULT_PROMPT_BLOCKS: list[dict[str, Any]] = [
    {"id": "main", "identifier": "main", "name": "Main System Prompt", "role": "system", "content": DEFAULT_MAIN_PROMPT, "enabled": True, "origin": "preset"},
    {"id": "worldInfoBefore", "identifier": "worldInfoBefore", "name": "World Info (Before)", "role": "system", "content": "", "enabled": True, "origin": "preset"},
    {"id": "personaDescription", "identifier": "personaDescription", "name": "User Persona", "role": "system", "content": "", "enabled": True, "origin": "preset"},
    {"id": "charDescription", "identifier": "charDescription", "name": "Character Description", "role": "system", "content": "", "enabled": True, "origin": "preset"},
    {"id": "charPersonality", "identifier": "charPersonality", "name": "Character Personality", "role": "system", "content": "", "enabled": True, "origin": "preset"},
    {"id": "scenario", "identifier": "scenario", "name": "Scenario", "role": "system", "content": "", "enabled": True, "origin": "preset"},
    {"id": "enhanceDefinitions", "identifier": "enhanceDefinitions", "name": "Enhance Definitions", "role": "system", "content": "", "enabled": True, "origin": "preset"},
    {"id": "nsfw", "identifier": "nsfw", "name": "Auxiliary / NSFW Prompt", "role": "system", "content": "", "enabled": True, "origin": "preset"},
    {"id": "worldInfoAfter", "identifier": "worldInfoAfter", "name": "World Info (After)", "role": "system", "content": "", "enabled": True, "origin": "preset"},
    {"id": "dialogueExamples", "identifier": "dialogueExamples", "name": "Dialogue Examples", "role": "system", "content": "", "enabled": True, "origin": "preset"},
    {"id": "chatHistory", "identifier": "chatHistory", "name": "Chat History", "role": "system", "content": "", "enabled": True, "origin": "preset"},
    {"id": "jailbreak", "identifier": "jailbreak", "name": "Post-History Instructions", "role": "system", "content": "", "enabled": True, "origin": "preset"},
]


@dataclass
class PromptContext:
    char: str
    user: str = "User"
    description: str = ""
    personality: str = ""
    scenario: str = ""
    persona: str = ""
    mes_example: str = ""
    card_system_prompt: str = ""
    card_post_history: str = ""
    depth_prompt: dict[str, Any] = field(default_factory=dict)
    active_window: str = ""
    last_user_message_at: datetime | None = None
    group: bool = False
    # SillyTavern variable macros ({{setvar}}, {{getvar}}, ...); None disables them
    variables: MacroVariables | None = None
    # stable seed for {{pick}} (the chat id), so picks survive regeneration
    chat_id: str = ""


@dataclass
class PromptSettings:
    main_prompt: str = DEFAULT_MAIN_PROMPT
    nsfw_prompt: str = ""
    jailbreak_prompt: str = ""
    enhance_definitions: str = ""
    prefer_character_prompt: bool = True
    prefer_character_jailbreak: bool = True
    personality_format: str = "{{personality}}"
    scenario_format: str = "{{scenario}}"
    new_chat_prompt: str = DEFAULT_NEW_CHAT
    new_example_chat_prompt: str = DEFAULT_NEW_EXAMPLE_CHAT
    tag_instructions: bool = True
    order: tuple[str, ...] = DEFAULT_ORDER
    disabled: tuple[str, ...] = ()
    blocks: list[dict[str, Any]] | None = None
    authors_note: str = ""
    authors_note_depth: int = 4
    authors_note_role: str = "system"
    context_limit: int = 0
    response_reserve: int = 400
    model: str = ""


@dataclass
class PromptMessage:
    role: str
    content: str
    identifier: str


@dataclass
class PromptAssembly:
    messages: list[PromptMessage]
    token_estimate: int
    budget: dict[str, Any]


# ---------------------------------------------------------------------------
# Macros
# ---------------------------------------------------------------------------
_DICE = re.compile(r"^(\d*)d(\d+)([+-]\d+)?$", re.IGNORECASE)


def _roll(spec: str, rng: random.Random) -> str:
    spec = spec.strip()
    if spec.isdigit():
        spec = f"1d{spec}"
    m = _DICE.match(spec)
    if not m:
        return spec
    count = max(1, min(100, int(m.group(1) or 1)))
    sides = max(1, int(m.group(2)))
    total = sum(rng.randint(1, sides) for _ in range(count)) + int(m.group(3) or 0)
    return str(total)


def substitute_macros(
    text: str,
    ctx: PromptContext,
    original: str | None = None,
    now: Callable[[], datetime] = datetime.now,
    rng: random.Random | None = None,
) -> str:
    """Replace SillyTavern-style ``{{macros}}`` (case-insensitive)."""
    if not text:
        return ""
    rng = rng or random.Random()
    current = now()

    def idle() -> str:
        if ctx.last_user_message_at is None:
            return "just now"
        secs = max(0, int((current - ctx.last_user_message_at).total_seconds()))
        if secs < 60:
            return "a few seconds"
        if secs < 3600:
            return f"{secs // 60} minutes"
        return f"{secs // 3600} hours"

    simple: dict[str, Callable[[], str]] = {
        "char": lambda: ctx.char,
        "user": lambda: ctx.user,
        "charifnotgroup": lambda: ctx.char,
        "group": lambda: ctx.char,
        "description": lambda: ctx.description,
        "personality": lambda: ctx.personality,
        "scenario": lambda: ctx.scenario,
        "persona": lambda: ctx.persona,
        "mesexamples": lambda: ctx.mes_example,
        "charprompt": lambda: ctx.card_system_prompt,
        "charjailbreak": lambda: ctx.card_post_history,
        "time": lambda: current.strftime("%I:%M %p").lstrip("0"),
        "date": lambda: current.strftime("%B %d, %Y").replace(" 0", " "),
        "weekday": lambda: current.strftime("%A"),
        "isotime": lambda: current.strftime("%H:%M"),
        "isodate": lambda: current.strftime("%Y-%m-%d"),
        "idle_duration": idle,
        "newline": lambda: "\n",
        "noop": lambda: "",
        "active_window": lambda: ctx.active_window or "the desktop",
        "original": lambda: original or "",
    }

    def repl(raw_body: str, pos: int) -> str | None:
        """Value for one macro body, or None to keep it as literal text."""
        body = raw_body.strip()
        low = body.lower()
        if low in simple:
            return simple[low]()
        if ctx.variables is not None:
            value = evaluate_variable_macro(body, ctx.variables)
            if value is not None:
                return value
        if low.startswith("pick::") or low.startswith("pick:") or low.startswith("pick "):
            options = body[4:].lstrip(": ")
            return pick(options, f"{ctx.chat_id}|{body}|{pos}")
        if low.startswith("random:") or low.startswith("random::"):
            sep = "::" if "::" in body[7:] else ","
            options = [o.strip() for o in body.split(":", 1)[1].lstrip(":").split(sep)]
            return rng.choice(options) if options else ""
        if low.startswith("roll:") or low.startswith("roll "):
            return _roll(body[5:].lstrip(":"), rng)
        if low.startswith("//"):
            return ""  # comment macro
        return None

    def expand(src: str, depth: int) -> str:
        """Left-to-right evaluation; a macro's arguments are expanded before the macro
        runs (so {{setvar::a::{{user}}}}{{getvar::a}} sees the set value), and a macro's
        result is expanded again (bounded) when it contains macros itself."""
        out: list[str] = []
        i = 0
        while i < len(src):
            start = src.find("{{", i)
            if start < 0:
                out.append(src[i:])
                break
            out.append(src[i:start])
            j, level = start + 2, 1
            while j < len(src) - 1 and level:
                if src.startswith("{{", j):
                    level += 1
                    j += 2
                elif src.startswith("}}", j):
                    level -= 1
                    j += 2
                else:
                    j += 1
            if level:  # unbalanced: the rest is literal text
                out.append(src[start:])
                break
            inner = src[start + 2 : j - 2]
            if "{{" in inner and depth < 8:
                inner = expand(inner, depth + 1)
            value = repl(inner, start) if inner.strip() else None
            if value is None:
                out.append("{{" + inner + "}}")
            else:
                out.append(expand(value, depth + 1) if "{{" in value and depth < 3 else value)
            i = j
        return "".join(out)

    out = expand(text, 0)
    if "{{trim}}" in out.lower():
        out = re.sub(r"\s*\{\{trim\}\}\s*", "", out, flags=re.IGNORECASE)
    return out


# ---------------------------------------------------------------------------
# Example dialogue
# ---------------------------------------------------------------------------
def parse_examples(mes_example: str, ctx: PromptContext) -> list[list[PromptMessage]]:
    """Split ``mes_example`` on <START> into blocks of example messages."""
    text = substitute_macros(mes_example or "", ctx).replace("\r\n", "\n")
    if not text.strip():
        return []
    blocks = [b.strip() for b in re.split(r"<START>", text, flags=re.IGNORECASE) if b.strip()]
    user_prefix = f"{ctx.user}:"
    char_prefix = f"{ctx.char}:"
    result: list[list[PromptMessage]] = []
    for block in blocks:
        msgs: list[PromptMessage] = []
        cur_role: str | None = None
        cur: list[str] = []

        def flush() -> None:
            if cur_role and "".join(cur).strip():
                msgs.append(PromptMessage(cur_role, "\n".join(cur).strip(), "dialogueExamples"))

        for line in block.split("\n"):
            stripped = line.strip()
            if stripped.startswith(user_prefix):
                flush()
                cur_role, cur = "user", [stripped[len(user_prefix):].strip()]
            elif stripped.startswith(char_prefix):
                flush()
                cur_role, cur = "assistant", [stripped[len(char_prefix):].strip()]
            else:
                if cur_role is None:
                    cur_role = "system"
                cur.append(line)
        flush()
        if msgs:
            result.append(msgs)
    return result


# ---------------------------------------------------------------------------
# Assembly
# ---------------------------------------------------------------------------
def _join_nonempty(*parts: str) -> str:
    return "\n".join(p.strip() for p in parts if p and p.strip())


def _msg_tokens(msg: PromptMessage, model: str = "") -> int:
    return count_message_tokens(msg.role, msg.content, model)


def _build_chat_history_block(
    ctx: PromptContext,
    history: list[dict[str, str]],
    s: PromptSettings,
    sub: Callable[[str], str],
    lore: "LoreResult | None",
) -> tuple[list[PromptMessage], list[PromptMessage]]:
    """Return ``(fixed_chat_items_or_header, turn_messages)`` and assemble injections."""
    header = PromptMessage("system", sub(s.new_chat_prompt), "chatHistory")
    turns = [
        PromptMessage("assistant" if h.get("role") == "assistant" else "user", h.get("content", ""), "chatHistory")
        for h in history
    ]
    return [header], turns


def _insert_depth_injections(
    chat_items: list[PromptMessage],
    ctx: PromptContext,
    s: PromptSettings,
    sub: Callable[[str], str],
    lore: "LoreResult | None",
) -> list[PromptMessage]:
    result = list(chat_items)

    # 1. Card depth prompt (Character's Note)
    dp = ctx.depth_prompt or {}
    if str(dp.get("prompt", "")).strip():
        depth = max(0, int(dp.get("depth", 4)))
        role = dp.get("role") if dp.get("role") in ("system", "user", "assistant") else "system"
        insert_at = max(1, len(result) - depth)
        result.insert(insert_at, PromptMessage(role, sub(dp["prompt"]), "depthPrompt"))

    # 2. User Author's Note + AN_TOP / AN_BOTTOM lore injections
    an_parts: list[str] = []
    if lore is not None and lore.an_top.strip():
        an_parts.append(lore.an_top.strip())
    if s.authors_note.strip():
        an_parts.append(sub(s.authors_note).strip())
    if lore is not None and lore.an_bottom.strip():
        an_parts.append(lore.an_bottom.strip())
    if an_parts:
        an_depth = max(0, int(s.authors_note_depth))
        an_role = s.authors_note_role if s.authors_note_role in ("system", "user", "assistant") else "system"
        insert_at = max(1, len(result) - an_depth)
        result.insert(insert_at, PromptMessage(an_role, "\n".join(an_parts), "authorsNote"))

    # 3. Lorebook at-depth entries
    if lore is not None and lore.at_depth:
        for depth, role, content in lore.at_depth:
            if not content.strip():
                continue
            r = role if role in ("system", "user", "assistant") else "system"
            insert_at = max(1, len(result) - max(0, int(depth)))
            result.insert(insert_at, PromptMessage(r, content.strip(), "worldInfoDepth"))

    return result


def assemble_prompt(
    ctx: PromptContext,
    history: list[dict[str, str]],
    settings: PromptSettings | None = None,
    world_info_before: str = "",
    world_info_after: str = "",
    lore: "LoreResult | None" = None,
    episodic_memory: str = "",
    chat_summary: str = "",
) -> PromptAssembly:
    """Assemble prompt messages with reorderable blocks, lorebook slots, Author's Note, and token budgeting."""
    s = settings or PromptSettings()

    def sub(text: str, original: str | None = None) -> str:
        out = substitute_macros(text, ctx, original)
        if lore is not None and lore.outlets and "{{outlet" in out.lower():
            for name, content in lore.outlets.items():
                out = re.sub(
                    r"\{\{outlet::?" + re.escape(name) + r"\}\}",
                    lambda _m, c=content: c,
                    out,
                    flags=re.IGNORECASE,
                )
        return out

    # Normalize block spec list
    if s.blocks:
        block_specs = list(s.blocks)
    else:
        block_specs = [
            {"id": ident, "identifier": ident, "role": "system", "content": "", "enabled": ident not in s.disabled, "origin": "preset"}
            for ident in s.order
        ]

    block_by_id = {b.get("identifier") or b.get("id"): b for b in block_specs}

    main_override = str((block_by_id.get("main") or {}).get("content") or "").strip()
    main_template = main_override or s.main_prompt
    if s.prefer_character_prompt and ctx.card_system_prompt.strip():
        main = sub(ctx.card_system_prompt, original=sub(main_template))
    else:
        main = sub(main_template)
    if s.tag_instructions:
        main = f"{main}\n\n{PHOEBE_TAG_INSTRUCTIONS}".strip()

    jb_override = str((block_by_id.get("jailbreak") or {}).get("content") or "").strip()
    jb_template = jb_override or s.jailbreak_prompt
    if s.prefer_character_jailbreak and ctx.card_post_history.strip():
        jailbreak = sub(ctx.card_post_history, original=sub(jb_template))
    else:
        jailbreak = sub(jb_template)

    enh_override = str((block_by_id.get("enhanceDefinitions") or {}).get("content") or "").strip()
    nsfw_override = str((block_by_id.get("nsfw") or {}).get("content") or "").strip()

    wi_before = _join_nonempty(lore.before_char if lore else "", world_info_before)
    wi_after = _join_nonempty(lore.after_char if lore else "", world_info_after)

    personality = sub(s.personality_format) if ctx.personality.strip() else ""
    scenario = sub(s.scenario_format) if ctx.scenario.strip() else ""

    examples: list[PromptMessage] = []
    if lore is not None and lore.em_top.strip():
        examples.append(PromptMessage("system", lore.em_top.strip(), "dialogueExamples"))
    for block in parse_examples(ctx.mes_example, ctx):
        examples.append(PromptMessage("system", sub(s.new_example_chat_prompt), "dialogueExamples"))
        examples.extend(block)
    if lore is not None and lore.em_bottom.strip():
        examples.append(PromptMessage("system", lore.em_bottom.strip(), "dialogueExamples"))

    static_slots: dict[str, list[PromptMessage]] = {
        "main": [PromptMessage("system", main, "main")],
        "worldInfoBefore": [PromptMessage("system", wi_before, "worldInfoBefore")],
        "personaDescription": [PromptMessage("system", sub(ctx.persona), "personaDescription")],
        "charDescription": [PromptMessage("system", sub(ctx.description), "charDescription")],
        "charPersonality": [PromptMessage("system", personality, "charPersonality")],
        "scenario": [PromptMessage("system", scenario, "scenario")],
        "enhanceDefinitions": [PromptMessage("system", sub(enh_override or s.enhance_definitions), "enhanceDefinitions")],
        "nsfw": [PromptMessage("system", sub(nsfw_override or s.nsfw_prompt), "nsfw")],
        "worldInfoAfter": [PromptMessage("system", wi_after, "worldInfoAfter")],
        "dialogueExamples": examples,
        "jailbreak": [PromptMessage("system", jailbreak, "jailbreak")],
    }

    # Build prefix/suffix around chatHistory and apply deterministic history pruning if context_limit > 0
    chat_enabled = any(
        (b.get("identifier") or b.get("id")) == "chatHistory" and b.get("enabled", True) is not False
        for b in block_specs
    )

    def _emit_non_history(b: dict[str, Any]) -> list[PromptMessage]:
        ident = str(b.get("identifier") or b.get("id") or "custom")
        if ident in static_slots and b.get("origin") != "custom":
            role_override = b.get("role")
            msgs = static_slots[ident]
            if role_override in ("system", "user", "assistant") and ident in ("main", "nsfw", "jailbreak", "enhanceDefinitions"):
                return [PromptMessage(role_override, m.content, m.identifier) for m in msgs if m.content.strip()]
            return [m for m in msgs if m.content.strip()]
        role = b.get("role") if b.get("role") in ("system", "user", "assistant") else "system"
        content = sub(str(b.get("content") or ""))
        return [PromptMessage(role, content, ident)] if content.strip() else []

    _, full_turns = _build_chat_history_block(ctx, history, s, sub, lore)
    pruned_count = 0
    kept_turns = list(full_turns)

    def _assemble_with_turns(turns: list[PromptMessage]) -> list[PromptMessage]:
        out: list[PromptMessage] = []
        mem_injected = False
        mem_text = (episodic_memory or "").strip()
        summary_text = (chat_summary or "").strip()
        for b in block_specs:
            if b.get("enabled", True) is False:
                continue
            ident = str(b.get("identifier") or b.get("id") or "custom")
            if ident == "chatHistory":
                if mem_text and not mem_injected:
                    out.append(PromptMessage("system", mem_text, "episodicMemory"))
                    mem_injected = True
                if summary_text:
                    out.append(PromptMessage("system", f"Summary of earlier conversation:\n{summary_text}", "chatSummary"))
                base = [PromptMessage("system", sub(s.new_chat_prompt), "chatHistory")] + turns
                for m in _insert_depth_injections(base, ctx, s, sub, lore):
                    if m.content.strip():
                        out.append(m)
            else:
                out.extend(_emit_non_history(b))
                if mem_text and not mem_injected and ident in ("worldInfoBefore", "main"):
                    out.append(PromptMessage("system", mem_text, "episodicMemory"))
                    mem_injected = True
        if mem_text and not mem_injected:
            out.insert(0, PromptMessage("system", mem_text, "episodicMemory"))
        return out

    assembled = _assemble_with_turns(kept_turns)
    total_est = estimate_tokens(assembled, s.model)

    available_budget = 0
    if s.context_limit > 0 and chat_enabled:
        available_budget = max(64, int(s.context_limit) - max(0, int(s.response_reserve)))
        while len(kept_turns) > 1 and total_est > available_budget:
            kept_turns.pop(0)
            pruned_count += 1
            assembled = _assemble_with_turns(kept_turns)
            total_est = estimate_tokens(assembled, s.model)

    history_tokens = sum(_msg_tokens(m, s.model) for m in kept_turns if m.content.strip())
    fixed_tokens = max(0, total_est - history_tokens)
    budget = {
        "context_limit": int(s.context_limit),
        "response_reserve": int(s.response_reserve),
        "available_budget": available_budget,
        "fixed_tokens": fixed_tokens,
        "history_tokens": history_tokens,
        "total_estimate": total_est,
        "pruned_messages": pruned_count,
        "tokenizer": tokenizer_name(s.model),
    }
    return PromptAssembly(messages=assembled, token_estimate=total_est, budget=budget)


def build_messages(
    ctx: PromptContext,
    history: list[dict[str, str]],
    settings: PromptSettings | None = None,
    world_info_before: str = "",
    world_info_after: str = "",
    lore: "LoreResult | None" = None,
) -> list[PromptMessage]:
    """Assemble the chat-completion message list in configured block order."""
    return assemble_prompt(ctx, history, settings, world_info_before, world_info_after, lore=lore).messages


def estimate_tokens(messages: list[PromptMessage], model: str = "") -> int:
    """Count prompt tokens via tiktoken (with ~4 chars/token fallback if unavailable)."""
    return sum(_msg_tokens(m, model) for m in messages)


__all__ = [
    "PromptContext",
    "PromptSettings",
    "PromptMessage",
    "PromptAssembly",
    "assemble_prompt",
    "build_messages",
    "substitute_macros",
    "parse_examples",
    "estimate_tokens",
    "DEFAULT_ORDER",
    "DEFAULT_PROMPT_BLOCKS",
    "DEFAULT_MAIN_PROMPT",
]
