"""Phoebe's workspace brain, modelled on OpenClaw's file-based agent workspace.

Everything Phoebe "is" and "knows" lives in plain Markdown files under ``brain/``,
which you can open and edit any time:

* ``SOUL.md``    personality (who she is)
* ``AGENTS.md``  operating rules (how she talks, acts and uses memory)
* ``USER.md``    what she knows about you
* ``MEMORY.md``  long-term facts she saved with ``remember``
* ``memory/YYYY-MM-DD.md``  daily notes: things she remembered, tasks she did
* ``skills/<name>/SKILL.md``  how-to guides; only their names + descriptions are
  put in her prompt, the full text is loaded on demand (OpenClaw's lazy skills)

The live persona is rebuilt from these files on every (re)connect, so edits and
new memories take effect without code changes.
"""

from __future__ import annotations

import datetime as _dt
import logging
import re
import threading
from pathlib import Path
from typing import Any

logger = logging.getLogger("phoebe.workspace")

ROOT = Path(__file__).resolve().parent / "brain"
_lock = threading.Lock()

MEMORY_TOOLS: list[dict[str, Any]] = [
    {
        "name": "remember",
        "description": "Save a fact about the user or something worth keeping long-term (their name, likes, projects, plans, preferences).",
        "parameters": {
            "type": "OBJECT",
            "properties": {"fact": {"type": "STRING", "description": "One self-contained sentence."}},
            "required": ["fact"],
        },
    },
    {
        "name": "recall",
        "description": "Search long-term memory and past daily notes for something mentioned before.",
        "parameters": {
            "type": "OBJECT",
            "properties": {"query": {"type": "STRING"}},
            "required": ["query"],
        },
    },
]


def _read(path: Path, limit: int = 6000) -> str:
    try:
        return path.read_text(encoding="utf-8").strip()[:limit]
    except OSError:
        return ""


def _today_file() -> Path:
    return ROOT / "memory" / f"{_dt.date.today().isoformat()}.md"


def skills_index() -> list[tuple[str, str, Path]]:
    """(name, description, path) for every skills/<name>/SKILL.md."""
    out = []
    for p in sorted((ROOT / "skills").glob("*/SKILL.md")):
        text = _read(p, 2000)
        name = re.search(r"^name:\s*(.+)$", text, re.M)
        desc = re.search(r"^description:\s*(.+)$", text, re.M)
        out.append(((name.group(1) if name else p.parent.name).strip(), (desc.group(1) if desc else "").strip(), p))
    return out


def load_skill(name: str) -> str:
    for n, _d, p in skills_index():
        if n == name or p.parent.name == name:
            return _read(p, 8000)
    return ""


def build_persona(extra: str = "") -> str:
    """System prompt for the live voice session: SOUL + AGENTS + USER + memory + skill list."""
    yesterday = ROOT / "memory" / f"{(_dt.date.today() - _dt.timedelta(days=1)).isoformat()}.md"
    parts = [
        _read(ROOT / "SOUL.md"),
        _read(ROOT / "AGENTS.md"),
        _read(ROOT / "USER.md"),
        "# Long-term memory\n" + (_read(ROOT / "MEMORY.md")[-4000:] or "(empty)"),
        "# Recent notes\n" + "\n".join(t for t in (_read(yesterday, 1500), _read(_today_file(), 3000)) if t),
        "# Skills your agent hands know\n"
        + "\n".join(f"- {n}: {d}" for n, d, _ in skills_index())
        + "\nThe do_task agent loads the matching skill automatically.",
    ]
    if extra:
        parts.append(extra)
    return "\n\n".join(p for p in parts if p.strip())


def append_daily(line: str) -> None:
    with _lock:
        path = _today_file()
        path.parent.mkdir(parents=True, exist_ok=True)
        stamp = _dt.datetime.now().strftime("%H:%M")
        with path.open("a", encoding="utf-8") as fh:
            fh.write(f"- {stamp} {line.strip()}\n")


def remember(fact: str) -> dict[str, Any]:
    fact = re.sub(r"\s+", " ", fact or "").strip()
    if not fact:
        return {"ok": False, "error": "empty fact"}
    with _lock:
        mem = ROOT / "MEMORY.md"
        existing = _read(mem, 200000).lower()
        if fact.lower() in existing:
            return {"ok": True, "result": "already remembered"}
        with mem.open("a", encoding="utf-8") as fh:
            fh.write(f"- {fact} ({_dt.date.today().isoformat()})\n")
    append_daily(f"Remembered: {fact}")
    logger.info("Remembered: %s", fact)
    return {"ok": True, "result": "saved"}


def recall(query: str, limit: int = 12) -> dict[str, Any]:
    """Keyword search over MEMORY.md and the daily notes (newest first)."""
    words = [w for w in re.findall(r"\w+", (query or "").lower()) if len(w) > 2]
    files = [ROOT / "MEMORY.md", ROOT / "USER.md"] + sorted((ROOT / "memory").glob("*.md"), reverse=True)
    hits: list[tuple[int, str]] = []
    for f in files:
        for line in _read(f, 200000).splitlines():
            low = line.lower()
            score = sum(1 for w in words if w in low)
            if score and line.strip():
                hits.append((score, f"{f.stem}: {line.strip()}"))
    hits.sort(key=lambda h: -h[0])
    found = [h[1] for h in hits[:limit]]
    return {"ok": True, "matches": found or ["nothing found"]}


def run_memory_tool(name: str, args: dict[str, Any]) -> dict[str, Any] | None:
    if name == "remember":
        return remember(str(args.get("fact") or ""))
    if name == "recall":
        return recall(str(args.get("query") or ""))
    return None


__all__ = [
    "ROOT",
    "MEMORY_TOOLS",
    "build_persona",
    "append_daily",
    "remember",
    "recall",
    "run_memory_tool",
    "skills_index",
    "load_skill",
]
