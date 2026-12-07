"""Streaming extraction of ``[EMOTION:X]`` / ``[ACTION:Y]`` tags from LLM output.

The model is told to start each reply with an optional emotion tag and may embed action
tags. Tags are removed from the visible text and surfaced as avatar events as soon as
they are complete, even when they arrive split across several streamed tokens.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

TAG_RE = re.compile(r"\[(EMOTION|ACTION)\s*:\s*([A-Za-z_][A-Za-z0-9_ -]{0,31})\]", re.IGNORECASE)
_MAX_TAG = 48

EMOTIONS = ("NEUTRAL", "HAPPY", "SAD", "ANGRY", "SURPRISED", "SMUG", "THINKING", "CHAOTIC", "DEADPAN", "SHY")


@dataclass
class TagEvent:
    kind: str  # "emotion" | "action"
    value: str


@dataclass
class TagStream:
    """Feed raw deltas; get back visible text + completed tag events."""

    _pending: str = ""
    visible: str = ""
    emotion: str | None = None
    actions: list[str] = field(default_factory=list)

    def feed(self, delta: str) -> tuple[str, list[TagEvent]]:
        buf = self._pending + delta
        events: list[TagEvent] = []
        out: list[str] = []
        while True:
            start = buf.find("[")
            if start < 0:
                out.append(buf)
                buf = ""
                break
            out.append(buf[:start])
            rest = buf[start:]
            m = TAG_RE.match(rest)
            if m:
                kind, value = m.group(1).lower(), m.group(2).strip().upper().replace(" ", "_")
                events.append(TagEvent(kind, value))
                if kind == "emotion":
                    self.emotion = value
                else:
                    self.actions.append(value)
                buf = rest[m.end() :]
                continue
            close = rest.find("]")
            if close < 0 and len(rest) < _MAX_TAG and re.fullmatch(r"\[[A-Za-z_ :0-9-]*", rest):
                buf = rest  # could still become a tag: hold it back
                break
            out.append("[")
            buf = rest[1:]
        self._pending = buf
        text = "".join(out)
        if not self.visible:
            text = text.lstrip()
        self.visible += text
        return text, events

    def finish(self) -> str:
        """Flush anything held back (an unfinished bracket is real text)."""
        tail = self._pending
        self._pending = ""
        self.visible += tail
        self.visible = self.visible.strip()
        return tail


def strip_tags(text: str) -> tuple[str, str | None, list[str]]:
    stream = TagStream()
    stream.feed(text)
    stream.finish()
    return stream.visible, stream.emotion, stream.actions


__all__ = ["TagStream", "TagEvent", "strip_tags", "EMOTIONS"]
