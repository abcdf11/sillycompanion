"""Pipe-chained STscript command runner with Quick Reply variable integration."""

from __future__ import annotations

import random
import re
from typing import Any, Awaitable, Callable

from ..macro_vars import MacroVariables, evaluate_variable_macro, js_string

_DICE_RE = re.compile(r"^(?:([1-9]\d?)d)?([1-9]\d{0,6})([+-]\d{1,5})?$", re.IGNORECASE)
_MACRO_RE = re.compile(r"\{\{([^{}]+)\}\}")


def _expand_vars(text: str, vars_obj: MacroVariables) -> str:
    def _sub(match: re.Match[str]) -> str:
        res = evaluate_variable_macro(match.group(1), vars_obj)
        return match.group(0) if res is None else res

    return _MACRO_RE.sub(_sub, text)


def parse_pipeline(script: str) -> list[str]:
    """Split a command pipeline on unquoted single ``|`` characters (leaving ``||`` intact)."""
    segments: list[str] = []
    cur: list[str] = []
    quote: str | None = None
    i = 0
    n = len(script)
    while i < n:
        ch = script[i]
        if quote:
            cur.append(ch)
            if ch == quote and (i == 0 or script[i - 1] != "\\"):
                quote = None
            i += 1
            continue
        if ch in ('"', "'"):
            quote = ch
            cur.append(ch)
            i += 1
            continue
        if ch == "|":
            if i + 1 < n and script[i + 1] == "|":
                cur.append("||")
                i += 2
                continue
            seg = "".join(cur).strip()
            if seg:
                segments.append(seg)
            cur = []
            i += 1
            continue
        cur.append(ch)
        i += 1
    tail = "".join(cur).strip()
    if tail:
        segments.append(tail)
    return segments


def _parse_kv_and_rest(arg: str) -> tuple[dict[str, str], str]:
    """Extract leading key=val flags and return remaining positional string."""
    flags: dict[str, str] = {}
    rest_parts: list[str] = []
    for tok in arg.split():
        if "=" in tok and not rest_parts and tok.split("=", 1)[0].replace("-", "").isalnum():
            k, v = tok.split("=", 1)
            flags[k.strip()] = v.strip().strip("\"'")
        else:
            rest_parts.append(tok)
    return flags, " ".join(rest_parts)


async def run_stscript(
    script: str,
    *,
    variables: MacroVariables | None = None,
    actions: dict[str, Callable[[str], Awaitable[str] | str]] | None = None,
) -> dict[str, Any]:
    """Execute a pipe-chained STscript program and return ``{output, pipe, steps}``."""
    vars_obj = variables or MacroVariables()
    hooks = actions or {}
    pipe = ""
    steps: list[dict[str, str]] = []
    segments = parse_pipeline(script.strip())

    for seg in segments:
        expanded = _expand_vars(seg.replace("{{pipe}}", pipe), vars_obj)
        if not expanded.startswith("/"):
            pipe = expanded
            steps.append({"command": "text", "result": pipe})
            continue
        cmd, _, raw_arg = expanded.partition(" ")
        cmd = cmd.lower()
        arg = raw_arg.strip()

        if cmd == "/echo":
            pipe = arg or pipe
            if "echo" in hooks:
                r = hooks["echo"](pipe)
                if hasattr(r, "__await__"):
                    await r
        elif cmd == "/pass":
            pipe = arg if arg else pipe
        elif cmd == "/setvar":
            flags, rest = _parse_kv_and_rest(arg)
            if "key" in flags:
                vars_obj.set(flags["key"], rest or pipe)
                pipe = rest or pipe
            else:
                k, _, v = arg.partition(" ")
                val = v if v else pipe
                if k:
                    vars_obj.set(k, val)
                pipe = val
        elif cmd == "/getvar":
            flags, rest = _parse_kv_and_rest(arg)
            key = flags.get("key") or (rest.split()[0] if rest else pipe)
            pipe = js_string(vars_obj.get(key)) if key else ""
        elif cmd == "/addvar":
            flags, rest = _parse_kv_and_rest(arg)
            if "key" in flags:
                k, val = flags["key"], (rest or pipe or "1")
            else:
                k, _, v = arg.partition(" ")
                val = v if v else (pipe or "1")
            pipe = js_string(vars_obj.add(k, val)) if k else pipe
        elif cmd == "/flushvar":
            flags, rest = _parse_kv_and_rest(arg)
            key = flags.get("key") or (rest.split()[0] if rest else "")
            if key:
                vars_obj.delete(key)
            pipe = ""
        elif cmd == "/roll":
            spec = arg or "1d20"
            m = _DICE_RE.match(spec)
            if not m:
                raise ValueError("Use dice syntax like /roll 1d20 or /roll 2d6+1.")
            count = int(m.group(1) or 1)
            sides = int(m.group(2))
            mod = int(m.group(3) or 0)
            pipe = str(sum(random.randint(1, sides) for _ in range(count)) + mod)
        elif cmd == "/if":
            # Supports `/if left == right /cmd ...` or `/if left != right /cmd ...`
            cond_match = re.match(r"^(.*?)\s*(==|!=|>=|<=|>|<)\s*(.*?)\s+(/.*)$", arg)
            if cond_match:
                left, op, right, subcmd = (
                    cond_match.group(1).strip().strip("\"'"),
                    cond_match.group(2),
                    cond_match.group(3).strip().strip("\"'"),
                    cond_match.group(4).strip(),
                )
                matched = False
                if op == "==":
                    matched = left == right
                elif op == "!=":
                    matched = left != right
                else:
                    try:
                        ln, rn = float(left), float(right)
                        matched = (ln > rn) if op == ">" else (ln >= rn) if op == ">=" else (ln < rn) if op == "<" else (ln <= rn)
                    except ValueError:
                        matched = False
                if matched:
                    sub = await run_stscript(subcmd, variables=vars_obj, actions=hooks)
                    pipe = sub["pipe"]
        elif cmd in ("/emote", "/action", "/walk", "/clear", "/agent", "/task", "/imagine", "/translate", "/send"):
            hook = hooks.get(cmd.lstrip("/"))
            if hook is None:
                raise ValueError(f"Unsupported command in this context: {cmd}")
            res = hook(arg or pipe)
            if hasattr(res, "__await__"):
                res = await res  # type: ignore[misc]
            pipe = str(res or "")
        else:
            raise ValueError(f"Unknown STscript command: {cmd}")

        steps.append({"command": cmd, "result": pipe})

    return {"output": pipe, "pipe": pipe, "steps": steps}


__all__ = ["parse_pipeline", "run_stscript"]
