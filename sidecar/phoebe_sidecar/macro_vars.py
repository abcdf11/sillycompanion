"""SillyTavern-compatible variable macros and ``{{pick}}``.

Implements the public behaviour of SillyTavern's ``variable-macros.js`` and
``variables.js`` (checked against the local reference, commit 82b64a45):

* local (per chat, stored in ``chat_metadata.variables``) and global variables
* ``setvar`` / ``getvar`` / ``addvar`` / ``incvar`` / ``decvar`` / ``hasvar``
  (alias ``varexists``) / ``deletevar`` (alias ``flushvar``) and the ``*globalvar``
  equivalents, plus ``setvarkey`` / ``getvarkey`` (aliases ``setvarindex`` /
  ``getvarindex``) for JSON objects/arrays stored in a variable
* value rules: ``get`` returns a number when the stored value is numeric, otherwise the
  stored text ('' when missing); ``add`` appends to a JSON array, adds numbers, or
  concatenates text; ``inc``/``dec`` are ``add ±1`` and return the new value
* arguments use ``::`` separators (``{{setvar::name::value}}``) or, for one-argument
  macros, a space (``{{getvar name}}``)

``{{pick::a,b,c}}`` chooses deterministically per chat and position (stable across
regenerations), unlike ``{{random}}``. No SillyTavern source is reused.
"""

from __future__ import annotations

import hashlib
import json
import math
from dataclasses import dataclass, field
from typing import Any

MAX_VALUE_CHARS = 100_000
MAX_VARIABLES = 2_000

_LOCAL = {
    "setvar": "set",
    "getvar": "get",
    "addvar": "add",
    "incvar": "inc",
    "decvar": "dec",
    "hasvar": "has",
    "varexists": "has",
    "deletevar": "delete",
    "flushvar": "delete",
    "setvarkey": "setkey",
    "setvarindex": "setkey",
    "getvarkey": "getkey",
    "getvarindex": "getkey",
}
_GLOBAL = {
    "setglobalvar": "set",
    "getglobalvar": "get",
    "addglobalvar": "add",
    "incglobalvar": "inc",
    "decglobalvar": "dec",
    "hasglobalvar": "has",
    "globalvarexists": "has",
    "deleteglobalvar": "delete",
    "flushglobalvar": "delete",
    "setglobalvarkey": "setkey",
    "setglobalvarindex": "setkey",
    "getglobalvarkey": "getkey",
    "getglobalvarindex": "getkey",
}
_ARITY = {"set": 2, "get": 1, "add": 2, "inc": 1, "dec": 1, "has": 1, "delete": 1, "setkey": 3, "getkey": 2}

MACRO_NAMES = frozenset(_LOCAL) | frozenset(_GLOBAL) | {"pick"}


def js_string(value: Any) -> str:
    """Render a value the way JavaScript's String() would (3 not 3.0, '' for None)."""
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, float):
        if math.isnan(value) or math.isinf(value):
            return ""
        if value.is_integer() and abs(value) < 1e21:
            return str(int(value))
        return repr(value)
    if isinstance(value, (list, dict)):
        return json.dumps(value, ensure_ascii=False, separators=(",", ":"))
    return str(value)


def _as_number(value: Any) -> float | None:
    """JavaScript ``Number(value)`` for the cases that matter here; None when NaN."""
    if isinstance(value, bool):
        return float(value)
    if isinstance(value, (int, float)):
        return float(value)
    if value is None:
        return 0.0
    text = str(value).strip()
    if text == "":
        return 0.0
    try:
        return float(text)
    except ValueError:
        return None


def _normalize_number(n: float) -> int | float:
    return int(n) if n.is_integer() else n


@dataclass
class MacroVariables:
    """Mutable variable state for one macro evaluation pass."""

    local: dict[str, Any] = field(default_factory=dict)
    global_: dict[str, Any] = field(default_factory=dict)
    local_dirty: bool = False
    global_dirty: bool = False

    @classmethod
    def from_state(cls, local: Any, global_: Any) -> "MacroVariables":
        return cls(
            local=dict(local) if isinstance(local, dict) else {},
            global_=dict(global_) if isinstance(global_, dict) else {},
        )

    # -- primitive operations (mirror variables.js) ----------------------
    def _scope(self, is_global: bool) -> dict[str, Any]:
        return self.global_ if is_global else self.local

    def _mark(self, is_global: bool) -> None:
        if is_global:
            self.global_dirty = True
        else:
            self.local_dirty = True

    def get(self, name: str, is_global: bool = False) -> Any:
        raw = self._scope(is_global).get(name)
        if raw is None:
            return ""
        if isinstance(raw, str) and raw.strip() == "":
            return raw
        n = _as_number(raw)
        return _normalize_number(n) if n is not None else raw

    def set(self, name: str, value: Any, is_global: bool = False) -> None:
        if not name:
            raise ValueError("Variable name cannot be empty.")
        scope = self._scope(is_global)
        if name not in scope and len(scope) >= MAX_VARIABLES:
            raise ValueError("Too many variables.")
        if isinstance(value, str) and len(value) > MAX_VALUE_CHARS:
            value = value[:MAX_VALUE_CHARS]
        scope[name] = value
        self._mark(is_global)

    def add(self, name: str, value: Any, is_global: bool = False) -> Any:
        current = self.get(name, is_global) or 0
        if isinstance(current, str):
            try:
                parsed = json.loads(current)
            except ValueError:
                parsed = None
            if isinstance(parsed, list):
                parsed.append(value)
                self.set(name, json.dumps(parsed, ensure_ascii=False, separators=(",", ":")), is_global)
                return parsed
        increment = _as_number(value)
        base = _as_number(current)
        if increment is None or base is None:
            text = js_string(current or "") + js_string(value)
            self.set(name, text, is_global)
            return text
        total = base + increment
        if math.isnan(total) or math.isinf(total):
            return ""
        total_out = _normalize_number(total)
        self.set(name, total_out, is_global)
        return total_out

    def has(self, name: str, is_global: bool = False) -> bool:
        return name in self._scope(is_global)

    def delete(self, name: str, is_global: bool = False) -> None:
        if self._scope(is_global).pop(name, None) is not None:
            self._mark(is_global)

    def set_key(self, name: str, key: str, value: Any, is_global: bool = False) -> None:
        raw = self._scope(is_global).get(name)
        try:
            container = json.loads(raw) if isinstance(raw, str) and raw.strip() else (raw if raw is not None else None)
        except ValueError:
            container = None
        index = _as_number(key)
        if isinstance(container, list) and index is not None and index.is_integer() and index >= 0:
            i = int(index)
            while len(container) <= i:
                container.append(None)
            container[i] = value
        else:
            if not isinstance(container, dict):
                container = {}
            container[key] = value
        self.set(name, json.dumps(container, ensure_ascii=False, separators=(",", ":")), is_global)

    def get_key(self, name: str, key: str, is_global: bool = False) -> Any:
        raw = self._scope(is_global).get(name)
        try:
            container = json.loads(raw) if isinstance(raw, str) else raw
        except ValueError:
            return self.get(name, is_global)
        index = _as_number(key)
        if isinstance(container, list) and index is not None and index.is_integer():
            i = int(index)
            value = container[i] if -len(container) <= i < len(container) else None
        elif isinstance(container, dict):
            value = container.get(key)
        else:
            return ""
        if isinstance(value, (dict, list)):
            return json.dumps(value, ensure_ascii=False, separators=(",", ":"))
        return "" if value is None else value


def _split_args(body: str, name_len: int, arity: int) -> list[str]:
    rest = body[name_len:]
    if rest.startswith("::"):
        parts = rest[2:].split("::", max(0, arity - 1))
    elif rest[:1].isspace():
        rest = rest.strip()
        parts = [rest] if arity <= 1 else rest.split(None, arity - 1)
    else:
        parts = []
    return [p.strip() if i < arity - 1 else p for i, p in enumerate(parts)]


def evaluate_variable_macro(body: str, variables: MacroVariables) -> str | None:
    """Evaluate one macro body (without braces). Returns None if it isn't a variable macro."""
    head = body.split("::", 1)[0].split(None, 1)[0].lower() if body.strip() else ""
    if head in _LOCAL:
        op, is_global = _LOCAL[head], False
    elif head in _GLOBAL:
        op, is_global = _GLOBAL[head], True
    else:
        return None
    args = _split_args(body.strip(), len(head), _ARITY[op])
    if len(args) < _ARITY[op] - (1 if op == "set" else 0) or not args or not args[0].strip():
        return ""  # malformed: SillyTavern renders nothing
    name = args[0].strip()
    if op == "set":
        variables.set(name, args[1] if len(args) > 1 else "", is_global)
        return ""
    if op == "get":
        return js_string(variables.get(name, is_global))
    if op == "add":
        result = variables.add(name, args[1] if len(args) > 1 else "", is_global)
        return "" if isinstance(result, list) else ""  # addvar renders nothing
    if op == "inc":
        return js_string(variables.add(name, 1, is_global))
    if op == "dec":
        return js_string(variables.add(name, -1, is_global))
    if op == "has":
        return "true" if variables.has(name, is_global) else "false"
    if op == "delete":
        variables.delete(name, is_global)
        return ""
    if op == "setkey":
        variables.set_key(name, args[1].strip(), args[2] if len(args) > 2 else "", is_global)
        return ""
    if op == "getkey":
        return js_string(variables.get_key(name, args[1].strip(), is_global))
    return None  # pragma: no cover


def pick(options_text: str, seed: str) -> str:
    """Deterministic choice for ``{{pick::a,b}}`` / ``{{pick::a::b}}``."""
    sep = "::" if "::" in options_text else ","
    options = [o.strip() for o in options_text.split(sep)]
    if not options:
        return ""
    digest = hashlib.sha256(seed.encode("utf-8")).digest()
    return options[int.from_bytes(digest[:8], "big") % len(options)]


__all__ = ["MacroVariables", "evaluate_variable_macro", "pick", "js_string", "MACRO_NAMES"]
