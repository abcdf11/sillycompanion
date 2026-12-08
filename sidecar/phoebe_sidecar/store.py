"""SQLite persistence: characters, chats, messages (with swipes) and settings.

One file (``phoebe.db``) in the user data directory, WAL mode, accessed from the
sidecar's event loop through a single connection guarded by a lock. Messages keep
every swipe (alternative reply) like SillyTavern; ``swipe_id`` selects the visible one.
"""

from __future__ import annotations

import json
import re
import sqlite3
import threading
import time
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

SCHEMA = """
PRAGMA journal_mode=WAL;
PRAGMA foreign_keys=ON;
CREATE TABLE IF NOT EXISTS characters (
    id          TEXT PRIMARY KEY,
    name        TEXT NOT NULL,
    card_json   TEXT NOT NULL,
    avatar_png  BLOB,
    created_at  REAL NOT NULL,
    updated_at  REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS chats (
    id                 TEXT PRIMARY KEY,
    character_id       TEXT NOT NULL REFERENCES characters(id) ON DELETE CASCADE,
    title              TEXT NOT NULL,
    parent_chat_id     TEXT,
    branch_message_id  TEXT,
    branch_swipe_index INTEGER,
    meta_json          TEXT NOT NULL DEFAULT '{}',
    created_at         REAL NOT NULL,
    updated_at         REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS chats_by_character ON chats(character_id, updated_at DESC);
CREATE TABLE IF NOT EXISTS messages (
    id          TEXT PRIMARY KEY,
    chat_id     TEXT NOT NULL REFERENCES chats(id) ON DELETE CASCADE,
    ordinal     INTEGER NOT NULL,
    role        TEXT NOT NULL CHECK (role IN ('user','assistant','system')),
    swipes      TEXT NOT NULL,          -- JSON list[str]
    swipe_meta  TEXT NOT NULL,          -- JSON list[{emotion, actions}]
    swipe_id    INTEGER NOT NULL DEFAULT 0,
    created_at  REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS messages_by_chat ON messages(chat_id, ordinal);
CREATE TABLE IF NOT EXISTS settings (
    key    TEXT PRIMARY KEY,
    value  TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS activity (
    id TEXT PRIMARY KEY,
    kind TEXT NOT NULL,
    text TEXT NOT NULL,
    created_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS lorebooks (
    id          TEXT PRIMARY KEY,
    name        TEXT NOT NULL,
    enabled     INTEGER NOT NULL DEFAULT 1,
    book_json   TEXT NOT NULL,
    created_at  REAL NOT NULL,
    updated_at  REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS mcp_servers (
    id               TEXT PRIMARY KEY,
    name             TEXT NOT NULL,
    command          TEXT NOT NULL,
    args_json        TEXT NOT NULL DEFAULT '[]',
    env_json         TEXT NOT NULL DEFAULT '{}',
    enabled          INTEGER NOT NULL DEFAULT 1,
    require_approval INTEGER NOT NULL DEFAULT 1,
    timeout_sec      REAL NOT NULL DEFAULT 20.0,
    created_at       REAL NOT NULL,
    updated_at       REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS agent_tasks (
    id             TEXT PRIMARY KEY,
    kind           TEXT NOT NULL,
    title          TEXT NOT NULL,
    status         TEXT NOT NULL,
    vision_granted INTEGER NOT NULL DEFAULT 0,
    summary        TEXT NOT NULL DEFAULT '',
    created_at     REAL NOT NULL,
    updated_at     REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS agent_tasks_recent ON agent_tasks(updated_at DESC);
CREATE TABLE IF NOT EXISTS agent_events (
    id           TEXT PRIMARY KEY,
    task_id      TEXT NOT NULL REFERENCES agent_tasks(id) ON DELETE CASCADE,
    kind         TEXT NOT NULL,
    tool         TEXT NOT NULL DEFAULT '',
    payload_json TEXT NOT NULL DEFAULT '{}',
    created_at   REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS agent_events_by_task ON agent_events(task_id, created_at ASC);
CREATE TABLE IF NOT EXISTS heartbeat_triggers (
    id            TEXT PRIMARY KEY,
    name          TEXT NOT NULL,
    kind          TEXT NOT NULL,
    enabled       INTEGER NOT NULL DEFAULT 1,
    interval_sec  INTEGER NOT NULL DEFAULT 300,
    cooldown_sec  INTEGER NOT NULL DEFAULT 120,
    match_pattern TEXT NOT NULL DEFAULT '',
    action        TEXT NOT NULL DEFAULT 'animate',
    prompt        TEXT NOT NULL DEFAULT '',
    created_at    REAL NOT NULL,
    updated_at    REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS regex_scripts (
    id             TEXT PRIMARY KEY,
    name           TEXT NOT NULL,
    enabled        INTEGER NOT NULL DEFAULT 1,
    find_regex     TEXT NOT NULL,
    replace_string TEXT NOT NULL DEFAULT '',
    placement_json TEXT NOT NULL DEFAULT '["ai_output"]',
    min_depth      INTEGER NOT NULL DEFAULT 0,
    max_depth      INTEGER NOT NULL DEFAULT 0,
    trim_json      TEXT NOT NULL DEFAULT '[]',
    sort_order     INTEGER NOT NULL DEFAULT 0,
    created_at     REAL NOT NULL,
    updated_at     REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS quick_replies (
    id         TEXT PRIMARY KEY,
    label      TEXT NOT NULL,
    command    TEXT NOT NULL,
    icon       TEXT NOT NULL DEFAULT '',
    enabled    INTEGER NOT NULL DEFAULT 1,
    sort_order INTEGER NOT NULL DEFAULT 0,
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS groups (
    id                   TEXT PRIMARY KEY,
    name                 TEXT NOT NULL,
    member_ids_json      TEXT NOT NULL DEFAULT '[]',
    muted_ids_json       TEXT NOT NULL DEFAULT '[]',
    activation_strategy  TEXT NOT NULL DEFAULT 'natural',
    allow_self_responses INTEGER NOT NULL DEFAULT 0,
    chat_id              TEXT NOT NULL DEFAULT '',
    created_at           REAL NOT NULL,
    updated_at           REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS databank_docs (
    id          TEXT PRIMARY KEY,
    name        TEXT NOT NULL,
    scope       TEXT NOT NULL DEFAULT 'global',
    scope_id    TEXT NOT NULL DEFAULT '',
    enabled     INTEGER NOT NULL DEFAULT 1,
    content     TEXT NOT NULL,
    chunks_json TEXT NOT NULL DEFAULT '[]',
    created_at  REAL NOT NULL,
    updated_at  REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS presets (
    id         TEXT PRIMARY KEY,
    name       TEXT NOT NULL,
    kind       TEXT NOT NULL DEFAULT 'chat_completion',
    data_json  TEXT NOT NULL,
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS themes (
    id         TEXT PRIMARY KEY,
    name       TEXT NOT NULL,
    data_json  TEXT NOT NULL,
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL
);
"""


def new_id() -> str:
    return uuid.uuid4().hex


@dataclass
class Message:
    id: str
    chat_id: str
    ordinal: int
    role: str
    swipes: list[str]
    swipe_meta: list[dict[str, Any]]
    swipe_id: int
    created_at: float

    @property
    def text(self) -> str:
        return self.swipes[self.swipe_id] if self.swipes else ""

    @property
    def meta(self) -> dict[str, Any]:
        return self.swipe_meta[self.swipe_id] if self.swipe_id < len(self.swipe_meta) else {}

    def view(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "chat_id": self.chat_id,
            "ordinal": self.ordinal,
            "role": self.role,
            "text": self.text,
            "swipe_id": self.swipe_id,
            "swipe_count": len(self.swipes),
            "emotion": self.meta.get("emotion"),
            "actions": self.meta.get("actions", []),
            **({"speaker_id": self.meta["speaker_id"]} if self.meta.get("speaker_id") else {}),
            **({"speaker_name": self.meta["speaker_name"]} if self.meta.get("speaker_name") else {}),
            "created_at": self.created_at,
            **({"tool_steps": self.meta["tool_steps"]} if self.meta.get("tool_steps") else {}),
            **({"attachments": self.meta["attachments"]} if self.meta.get("attachments") else {}),
        }


class Store:
    def __init__(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        self.path = path
        self._db = sqlite3.connect(str(path), check_same_thread=False, isolation_level=None)
        self._db.row_factory = sqlite3.Row
        self._lock = threading.RLock()
        with self._lock:
            self._db.executescript(SCHEMA)
            self._migrate()

    def _migrate(self) -> None:
        cols = {row["name"] for row in self._db.execute("PRAGMA table_info(chats)").fetchall()}
        alters = {
            "parent_chat_id": "ALTER TABLE chats ADD COLUMN parent_chat_id TEXT",
            "branch_message_id": "ALTER TABLE chats ADD COLUMN branch_message_id TEXT",
            "branch_swipe_index": "ALTER TABLE chats ADD COLUMN branch_swipe_index INTEGER",
            "meta_json": "ALTER TABLE chats ADD COLUMN meta_json TEXT NOT NULL DEFAULT '{}'",
        }
        for col, sql in alters.items():
            if col not in cols:
                self._db.execute(sql)

    def close(self) -> None:
        with self._lock:
            self._db.close()

    def add_activity(self, kind: str, text: str) -> None:
        with self._lock:
            self._db.execute("INSERT INTO activity VALUES(?,?,?,?)", (new_id(), kind, text, time.time()))
            self._db.execute("DELETE FROM activity WHERE id NOT IN (SELECT id FROM activity ORDER BY created_at DESC LIMIT 1000)")

    def activity(self, limit: int = 40) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._db.execute("SELECT * FROM activity ORDER BY created_at DESC LIMIT ?", (limit,)).fetchall()
        return [dict(row) for row in rows]

    # -- settings -------------------------------------------------------
    def get_settings(self, defaults: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            rows = self._db.execute("SELECT key, value FROM settings").fetchall()
        out = dict(defaults)
        for r in rows:
            try:
                out[r["key"]] = json.loads(r["value"])
            except json.JSONDecodeError:
                continue
        return out

    def update_settings(self, patch: dict[str, Any]) -> None:
        with self._lock:
            self._db.executemany(
                "INSERT INTO settings(key, value) VALUES(?, ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                [(k, json.dumps(v)) for k, v in patch.items()],
            )

    # -- characters -----------------------------------------------------
    def save_character(self, card: dict[str, Any], avatar_png: bytes | None, character_id: str | None = None) -> str:
        now = time.time()
        cid = character_id or new_id()
        name = card["data"]["name"]
        with self._lock:
            self._db.execute(
                "INSERT INTO characters(id, name, card_json, avatar_png, created_at, updated_at) VALUES(?,?,?,?,?,?) "
                "ON CONFLICT(id) DO UPDATE SET name=excluded.name, card_json=excluded.card_json, "
                "avatar_png=COALESCE(excluded.avatar_png, characters.avatar_png), updated_at=excluded.updated_at",
                (cid, name, json.dumps(card, ensure_ascii=False), avatar_png, now, now),
            )
        return cid

    def get_character(self, character_id: str) -> tuple[dict[str, Any], bytes | None] | None:
        with self._lock:
            row = self._db.execute("SELECT card_json, avatar_png FROM characters WHERE id=?", (character_id,)).fetchone()
        if row is None:
            return None
        return json.loads(row["card_json"]), row["avatar_png"]

    def list_characters(self) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._db.execute(
                "SELECT id, name, card_json, avatar_png IS NOT NULL AS has_avatar, updated_at FROM characters ORDER BY name COLLATE NOCASE"
            ).fetchall()
        out = []
        for r in rows:
            card = json.loads(r["card_json"])
            data = card.get("data", {})
            out.append(
                {
                    "id": r["id"],
                    "name": r["name"],
                    "creator": data.get("creator", ""),
                    "tags": data.get("tags", []),
                    "has_avatar": bool(r["has_avatar"]),
                    "updated_at": r["updated_at"],
                }
            )
        return out

    def delete_character(self, character_id: str) -> None:
        with self._lock:
            self._db.execute("DELETE FROM characters WHERE id=?", (character_id,))

    # -- chats ----------------------------------------------------------
    def create_chat(self, character_id: str, title: str) -> str:
        now = time.time()
        chat_id = new_id()
        with self._lock:
            self._db.execute(
                "INSERT INTO chats(id, character_id, title, meta_json, created_at, updated_at) VALUES(?,?,?,'{}',?,?)",
                (chat_id, character_id, title, now, now),
            )
        return chat_id

    def list_chats(self, character_id: str) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._db.execute(
                """
                SELECT c.id, c.character_id, c.title, c.parent_chat_id, c.branch_message_id,
                       c.branch_swipe_index, c.created_at, c.updated_at,
                       (SELECT COUNT(*) FROM messages m WHERE m.chat_id = c.id) AS message_count,
                       (SELECT m2.swipes FROM messages m2 WHERE m2.chat_id = c.id ORDER BY m2.ordinal DESC LIMIT 1) AS last_swipes,
                       (SELECT m2.swipe_id FROM messages m2 WHERE m2.chat_id = c.id ORDER BY m2.ordinal DESC LIMIT 1) AS last_swipe_id
                FROM chats c
                WHERE c.character_id = ?
                ORDER BY c.updated_at DESC
                """,
                (character_id,),
            ).fetchall()
        out: list[dict[str, Any]] = []
        for r in rows:
            preview = ""
            if r["last_swipes"]:
                try:
                    sw = json.loads(r["last_swipes"])
                    sid = int(r["last_swipe_id"] or 0)
                    if sw:
                        preview = str(sw[max(0, min(sid, len(sw) - 1))])[:120]
                except Exception:
                    pass
            out.append(
                {
                    "id": r["id"],
                    "character_id": r["character_id"],
                    "title": r["title"],
                    "parent_chat_id": r["parent_chat_id"],
                    "branch_message_id": r["branch_message_id"],
                    "branch_swipe_index": r["branch_swipe_index"],
                    "message_count": int(r["message_count"] or 0),
                    "preview": preview,
                    "created_at": r["created_at"],
                    "updated_at": r["updated_at"],
                }
            )
        return out

    def get_chat(self, chat_id: str) -> dict[str, Any] | None:
        with self._lock:
            r = self._db.execute("SELECT * FROM chats WHERE id=?", (chat_id,)).fetchone()
        return dict(r) if r else None

    def rename_chat(self, chat_id: str, title: str) -> None:
        clean = title.strip()[:120] or "Untitled chat"
        with self._lock:
            self._db.execute("UPDATE chats SET title=?, updated_at=? WHERE id=?", (clean, time.time(), chat_id))

    def delete_chat(self, chat_id: str) -> None:
        with self._lock:
            self._db.execute("DELETE FROM chats WHERE id=?", (chat_id,))

    def get_chat_meta(self, chat_id: str) -> dict[str, Any]:
        with self._lock:
            row = self._db.execute("SELECT meta_json FROM chats WHERE id=?", (chat_id,)).fetchone()
        if row is None or not row["meta_json"]:
            return {}
        try:
            data = json.loads(row["meta_json"])
            return data if isinstance(data, dict) else {}
        except json.JSONDecodeError:
            return {}

    def set_chat_meta(self, chat_id: str, meta: dict[str, Any]) -> None:
        with self._lock:
            self._db.execute(
                "UPDATE chats SET meta_json=? WHERE id=?",
                (json.dumps(meta, ensure_ascii=False), chat_id),
            )

    def branch_chat(self, chat_id: str, message_id: str, swipe_index: int | None = None) -> str:
        """Atomically clone the chat prefix through ``message_id`` into a new branched chat."""
        now = time.time()
        new_chat_id = new_id()
        with self._lock:
            self._db.execute("BEGIN IMMEDIATE")
            try:
                src = self._db.execute("SELECT * FROM chats WHERE id=?", (chat_id,)).fetchone()
                if src is None:
                    raise KeyError("Chat not found.")
                target = self._db.execute(
                    "SELECT * FROM messages WHERE id=? AND chat_id=?",
                    (message_id, chat_id),
                ).fetchone()
                if target is None:
                    raise KeyError("Message does not belong to this chat.")

                prefix = self._db.execute(
                    "SELECT * FROM messages WHERE chat_id=? AND ordinal <= ? ORDER BY ordinal",
                    (chat_id, target["ordinal"]),
                ).fetchall()

                existing_titles = {
                    r["title"]
                    for r in self._db.execute(
                        "SELECT title FROM chats WHERE character_id=?", (src["character_id"],)
                    ).fetchall()
                }
                base = re.sub(r"\s*-\s*Branch #\d+$", "", str(src["title"]))
                n = 1
                while f"{base} - Branch #{n}" in existing_titles:
                    n += 1
                branch_title = f"{base} - Branch #{n}"

                leaf_swipes = json.loads(target["swipes"])
                chosen_swipe = int(target["swipe_id"]) if swipe_index is None else int(swipe_index)
                if chosen_swipe < 0 or chosen_swipe >= max(1, len(leaf_swipes)):
                    raise ValueError("Invalid swipe index for branch.")

                self._db.execute(
                    "INSERT INTO chats(id, character_id, title, parent_chat_id, branch_message_id, branch_swipe_index, meta_json, created_at, updated_at) "
                    "VALUES(?,?,?,?,?,?,?,?,?)",
                    (
                        new_chat_id,
                        src["character_id"],
                        branch_title,
                        chat_id,
                        message_id,
                        chosen_swipe,
                        src["meta_json"] or "{}",
                        now,
                        now,
                    ),
                )

                for row in prefix:
                    sid = chosen_swipe if row["id"] == message_id else int(row["swipe_id"])
                    self._db.execute(
                        "INSERT INTO messages(id, chat_id, ordinal, role, swipes, swipe_meta, swipe_id, created_at) VALUES(?,?,?,?,?,?,?,?)",
                        (
                            new_id(),
                            new_chat_id,
                            row["ordinal"],
                            row["role"],
                            row["swipes"],
                            row["swipe_meta"],
                            sid,
                            row["created_at"],
                        ),
                    )
                self._db.execute("COMMIT")
            except Exception:
                self._db.execute("ROLLBACK")
                raise
        return new_chat_id

    def export_chat_jsonl(self, chat_id: str, char_name: str, user_name: str) -> str:
        """Serialize a chat into SillyTavern-compatible JSONL."""
        chat = self.get_chat(chat_id)
        if chat is None:
            raise KeyError("Chat not found.")
        meta = self.get_chat_meta(chat_id)
        header = {
            "user_name": user_name,
            "character_name": char_name,
            "create_date": datetime.fromtimestamp(chat["created_at"], tz=timezone.utc).isoformat(),
            "chat_metadata": {
                **meta,
                "parent_chat_id": chat.get("parent_chat_id"),
                "branch_message_id": chat.get("branch_message_id"),
                "branch_swipe_index": chat.get("branch_swipe_index"),
            },
        }
        lines = [json.dumps(header, ensure_ascii=False)]
        for msg in self.messages(chat_id):
            is_user = msg.role == "user"
            is_system = msg.role == "system"
            speaker = user_name if is_user else ("System" if is_system else char_name)
            lines.append(
                json.dumps(
                    {
                        "name": speaker,
                        "is_user": is_user,
                        "is_system": is_system,
                        "send_date": datetime.fromtimestamp(msg.created_at, tz=timezone.utc).isoformat(),
                        "mes": msg.text,
                        "swipes": msg.swipes,
                        "swipe_id": msg.swipe_id,
                        "swipe_info": msg.swipe_meta,
                    },
                    ensure_ascii=False,
                )
            )
        return "\n".join(lines) + "\n"

    def import_chat_jsonl(self, character_id: str, title: str, jsonl_text: str) -> str:
        """Import a SillyTavern JSONL chat transcript into a new chat."""
        lines = [ln.strip() for ln in jsonl_text.replace("\r\n", "\n").split("\n") if ln.strip()]
        if not lines:
            raise ValueError("JSONL chat file is empty.")

        parsed: list[dict[str, Any]] = []
        for idx, line in enumerate(lines):
            try:
                obj = json.loads(line)
            except json.JSONDecodeError as exc:
                raise ValueError(f"Invalid JSON on line {idx + 1}: {exc}") from exc
            if not isinstance(obj, dict):
                raise ValueError(f"Line {idx + 1} is not a JSON object.")
            parsed.append(obj)

        meta: dict[str, Any] = {}
        msg_objs = parsed
        first = parsed[0]
        if "mes" not in first and ("user_name" in first or "character_name" in first or "chat_metadata" in first):
            raw_meta = first.get("chat_metadata")
            if isinstance(raw_meta, dict):
                meta = raw_meta
            msg_objs = parsed[1:]

        now = time.time()
        chat_id = new_id()
        clean_title = title.strip()[:120] or f"Imported - {datetime.now():%Y-%m-%d @%Hh %Mm}"
        with self._lock:
            self._db.execute("BEGIN IMMEDIATE")
            try:
                self._db.execute(
                    "INSERT INTO chats(id, character_id, title, meta_json, created_at, updated_at) VALUES(?,?,?,?,?,?)",
                    (chat_id, character_id, clean_title, json.dumps(meta, ensure_ascii=False), now, now),
                )
                for ordinal, item in enumerate(msg_objs):
                    if item.get("is_system"):
                        role = "system"
                    elif item.get("is_user"):
                        role = "user"
                    else:
                        role = "assistant"
                    mes = str(item.get("mes") or "")
                    swipes_raw = item.get("swipes")
                    if isinstance(swipes_raw, list) and swipes_raw:
                        swipes = [str(s) for s in swipes_raw]
                    else:
                        swipes = [mes]
                    swipe_id = int(item.get("swipe_id") or 0)
                    swipe_id = max(0, min(swipe_id, len(swipes) - 1))
                    info_raw = item.get("swipe_info")
                    if isinstance(info_raw, list):
                        swipe_meta = [m if isinstance(m, dict) else {} for m in info_raw]
                    else:
                        swipe_meta = [{} for _ in swipes]
                    while len(swipe_meta) < len(swipes):
                        swipe_meta.append({})

                    self._db.execute(
                        "INSERT INTO messages(id, chat_id, ordinal, role, swipes, swipe_meta, swipe_id, created_at) VALUES(?,?,?,?,?,?,?,?)",
                        (new_id(), chat_id, ordinal, role, json.dumps(swipes), json.dumps(swipe_meta), swipe_id, now + ordinal * 0.001),
                    )
                self._db.execute("COMMIT")
            except Exception:
                self._db.execute("ROLLBACK")
                raise
        return chat_id

    # -- lorebooks ------------------------------------------------------
    def list_lorebooks(self) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._db.execute(
                "SELECT id, name, enabled, book_json, created_at, updated_at FROM lorebooks ORDER BY name COLLATE NOCASE"
            ).fetchall()
        out: list[dict[str, Any]] = []
        for r in rows:
            try:
                book = json.loads(r["book_json"])
                entries = book.get("entries", [])
                entry_count = len(entries) if isinstance(entries, (list, dict)) else 0
            except Exception:
                entry_count = 0
            out.append(
                {
                    "id": r["id"],
                    "name": r["name"],
                    "enabled": bool(r["enabled"]),
                    "entry_count": entry_count,
                    "created_at": r["created_at"],
                    "updated_at": r["updated_at"],
                }
            )
        return out

    def get_lorebook(self, lorebook_id: str) -> dict[str, Any] | None:
        with self._lock:
            r = self._db.execute("SELECT * FROM lorebooks WHERE id=?", (lorebook_id,)).fetchone()
        if r is None:
            return None
        return {
            "id": r["id"],
            "name": r["name"],
            "enabled": bool(r["enabled"]),
            "book": json.loads(r["book_json"]),
            "created_at": r["created_at"],
            "updated_at": r["updated_at"],
        }

    def save_lorebook(
        self,
        name: str,
        book: dict[str, Any],
        enabled: bool = True,
        lorebook_id: str | None = None,
    ) -> str:
        now = time.time()
        lid = lorebook_id or new_id()
        clean_name = name.strip()[:120] or "Untitled Lorebook"
        with self._lock:
            self._db.execute(
                "INSERT INTO lorebooks(id, name, enabled, book_json, created_at, updated_at) VALUES(?,?,?,?,?,?) "
                "ON CONFLICT(id) DO UPDATE SET name=excluded.name, enabled=excluded.enabled, book_json=excluded.book_json, updated_at=excluded.updated_at",
                (lid, clean_name, 1 if enabled else 0, json.dumps(book, ensure_ascii=False), now, now),
            )
        return lid

    def delete_lorebook(self, lorebook_id: str) -> None:
        with self._lock:
            self._db.execute("DELETE FROM lorebooks WHERE id=?", (lorebook_id,))

    # -- MCP servers ----------------------------------------------------
    def list_mcp_servers(self, redact_env: bool = True) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._db.execute("SELECT * FROM mcp_servers ORDER BY name COLLATE NOCASE").fetchall()
        out: list[dict[str, Any]] = []
        for r in rows:
            env = json.loads(r["env_json"]) if r["env_json"] else {}
            out.append(
                {
                    "id": r["id"],
                    "name": r["name"],
                    "command": r["command"],
                    "args": json.loads(r["args_json"]) if r["args_json"] else [],
                    "env": {k: "[redacted]" for k in env} if redact_env else env,
                    "env_keys": sorted(env.keys()),
                    "enabled": bool(r["enabled"]),
                    "require_approval": bool(r["require_approval"]),
                    "timeout_sec": float(r["timeout_sec"]),
                    "created_at": r["created_at"],
                    "updated_at": r["updated_at"],
                }
            )
        return out

    def get_mcp_server(self, server_id: str) -> dict[str, Any] | None:
        with self._lock:
            r = self._db.execute("SELECT * FROM mcp_servers WHERE id=?", (server_id,)).fetchone()
        if r is None:
            return None
        return {
            "id": r["id"],
            "name": r["name"],
            "command": r["command"],
            "args": json.loads(r["args_json"]) if r["args_json"] else [],
            "env": json.loads(r["env_json"]) if r["env_json"] else {},
            "enabled": bool(r["enabled"]),
            "require_approval": bool(r["require_approval"]),
            "timeout_sec": float(r["timeout_sec"]),
            "created_at": r["created_at"],
            "updated_at": r["updated_at"],
        }

    def save_mcp_server(
        self,
        name: str,
        command: str,
        args: list[str] | None = None,
        env: dict[str, str] | None = None,
        enabled: bool = True,
        require_approval: bool = True,
        timeout_sec: float = 20.0,
        server_id: str | None = None,
    ) -> str:
        now = time.time()
        sid = server_id or new_id()
        clean_name = name.strip()[:120] or "MCP Server"
        clean_cmd = command.strip()
        if not clean_cmd:
            raise ValueError("MCP server command is required.")
        args_list = [str(a) for a in (args or [])]
        env_map = {str(k): str(v) for k, v in (env or {}).items() if str(k).strip()}
        with self._lock:
            # Preserve existing env values when editing if caller passed "[redacted]" placeholders
            existing = self.get_mcp_server(sid)
            if existing is not None:
                old_env = existing.get("env", {})
                for k, v in list(env_map.items()):
                    if v == "[redacted]" and k in old_env:
                        env_map[k] = old_env[k]
            self._db.execute(
                "INSERT INTO mcp_servers(id, name, command, args_json, env_json, enabled, require_approval, timeout_sec, created_at, updated_at) "
                "VALUES(?,?,?,?,?,?,?,?,?,?) "
                "ON CONFLICT(id) DO UPDATE SET name=excluded.name, command=excluded.command, args_json=excluded.args_json, "
                "env_json=excluded.env_json, enabled=excluded.enabled, require_approval=excluded.require_approval, "
                "timeout_sec=excluded.timeout_sec, updated_at=excluded.updated_at",
                (
                    sid,
                    clean_name,
                    clean_cmd,
                    json.dumps(args_list, ensure_ascii=False),
                    json.dumps(env_map, ensure_ascii=False),
                    1 if enabled else 0,
                    1 if require_approval else 0,
                    max(1.0, min(120.0, float(timeout_sec))),
                    now,
                    now,
                ),
            )
        return sid

    def delete_mcp_server(self, server_id: str) -> None:
        with self._lock:
            self._db.execute("DELETE FROM mcp_servers WHERE id=?", (server_id,))

    # -- Agent tasks & audit events -------------------------------------
    def create_agent_task(self, kind: str, title: str, status: str = "running", vision_granted: bool = False) -> str:
        now = time.time()
        tid = new_id()
        with self._lock:
            self._db.execute(
                "INSERT INTO agent_tasks(id, kind, title, status, vision_granted, summary, created_at, updated_at) VALUES(?,?,?,?,?,'',?,?)",
                (tid, kind[:40], title[:200], status[:40], 1 if vision_granted else 0, now, now),
            )
        return tid

    def update_agent_task(
        self,
        task_id: str,
        status: str,
        summary: str | None = None,
        vision_granted: bool | None = None,
    ) -> None:
        now = time.time()
        with self._lock:
            if summary is not None and vision_granted is not None:
                self._db.execute(
                    "UPDATE agent_tasks SET status=?, summary=?, vision_granted=?, updated_at=? WHERE id=?",
                    (status[:40], summary[:1000], 1 if vision_granted else 0, now, task_id),
                )
            elif summary is not None:
                self._db.execute(
                    "UPDATE agent_tasks SET status=?, summary=?, updated_at=? WHERE id=?",
                    (status[:40], summary[:1000], now, task_id),
                )
            elif vision_granted is not None:
                self._db.execute(
                    "UPDATE agent_tasks SET status=?, vision_granted=?, updated_at=? WHERE id=?",
                    (status[:40], 1 if vision_granted else 0, now, task_id),
                )
            else:
                self._db.execute(
                    "UPDATE agent_tasks SET status=?, updated_at=? WHERE id=?",
                    (status[:40], now, task_id),
                )

    def add_agent_event(self, task_id: str, kind: str, tool: str = "", payload: dict[str, Any] | None = None) -> str:
        now = time.time()
        eid = new_id()
        with self._lock:
            self._db.execute(
                "INSERT INTO agent_events(id, task_id, kind, tool, payload_json, created_at) VALUES(?,?,?,?,?,?)",
                (eid, task_id, kind[:60], tool[:160], json.dumps(payload or {}, ensure_ascii=False), now),
            )
            self._db.execute("UPDATE agent_tasks SET updated_at=? WHERE id=?", (now, task_id))
        return eid

    def list_agent_tasks(self, limit: int = 40) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._db.execute(
                "SELECT * FROM agent_tasks ORDER BY updated_at DESC LIMIT ?",
                (max(1, min(200, limit)),),
            ).fetchall()
        return [
            {
                "id": r["id"],
                "kind": r["kind"],
                "title": r["title"],
                "status": r["status"],
                "vision_granted": bool(r["vision_granted"]),
                "summary": r["summary"],
                "created_at": r["created_at"],
                "updated_at": r["updated_at"],
            }
            for r in rows
        ]

    def list_agent_events(self, task_id: str, limit: int = 100) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._db.execute(
                "SELECT * FROM agent_events WHERE task_id=? ORDER BY created_at ASC LIMIT ?",
                (task_id, max(1, min(500, limit))),
            ).fetchall()
        return [
            {
                "id": r["id"],
                "task_id": r["task_id"],
                "kind": r["kind"],
                "tool": r["tool"],
                "payload": json.loads(r["payload_json"]) if r["payload_json"] else {},
                "created_at": r["created_at"],
            }
            for r in rows
        ]

    # -- Heartbeat triggers ---------------------------------------------
    def list_heartbeat_triggers(self) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._db.execute("SELECT * FROM heartbeat_triggers ORDER BY name COLLATE NOCASE").fetchall()
        return [
            {
                "id": r["id"],
                "name": r["name"],
                "kind": r["kind"],
                "enabled": bool(r["enabled"]),
                "interval_sec": int(r["interval_sec"]),
                "cooldown_sec": int(r["cooldown_sec"]),
                "match_pattern": r["match_pattern"],
                "action": r["action"],
                "prompt": r["prompt"],
                "created_at": r["created_at"],
                "updated_at": r["updated_at"],
            }
            for r in rows
        ]

    def save_heartbeat_trigger(
        self,
        name: str,
        kind: str,
        enabled: bool = True,
        interval_sec: int = 300,
        cooldown_sec: int = 120,
        match_pattern: str = "",
        action: str = "animate",
        prompt: str = "",
        trigger_id: str | None = None,
    ) -> str:
        now = time.time()
        tid = trigger_id or new_id()
        if kind not in ("interval", "idle", "app_change"):
            raise ValueError("Invalid trigger kind.")
        if action not in ("silent", "animate", "chat"):
            raise ValueError("Invalid trigger action.")
        with self._lock:
            self._db.execute(
                "INSERT INTO heartbeat_triggers(id, name, kind, enabled, interval_sec, cooldown_sec, match_pattern, action, prompt, created_at, updated_at) "
                "VALUES(?,?,?,?,?,?,?,?,?,?,?) "
                "ON CONFLICT(id) DO UPDATE SET name=excluded.name, kind=excluded.kind, enabled=excluded.enabled, "
                "interval_sec=excluded.interval_sec, cooldown_sec=excluded.cooldown_sec, match_pattern=excluded.match_pattern, "
                "action=excluded.action, prompt=excluded.prompt, updated_at=excluded.updated_at",
                (
                    tid,
                    name.strip()[:120] or "Trigger",
                    kind,
                    1 if enabled else 0,
                    max(5, min(86400, int(interval_sec))),
                    max(5, min(86400, int(cooldown_sec))),
                    match_pattern[:200],
                    action,
                    prompt[:2000],
                    now,
                    now,
                ),
            )
        return tid

    def delete_heartbeat_trigger(self, trigger_id: str) -> None:
        with self._lock:
            self._db.execute("DELETE FROM heartbeat_triggers WHERE id=?", (trigger_id,))

    def latest_chat(self, character_id: str) -> str | None:
        with self._lock:
            row = self._db.execute(
                "SELECT id FROM chats WHERE character_id=? ORDER BY updated_at DESC LIMIT 1", (character_id,)
            ).fetchone()
        return row["id"] if row else None

    def chat_character(self, chat_id: str) -> str | None:
        with self._lock:
            row = self._db.execute("SELECT character_id FROM chats WHERE id=?", (chat_id,)).fetchone()
        return row["character_id"] if row else None

    def touch_chat(self, chat_id: str) -> None:
        with self._lock:
            self._db.execute("UPDATE chats SET updated_at=? WHERE id=?", (time.time(), chat_id))

    # -- messages -------------------------------------------------------
    def _row_to_message(self, r: sqlite3.Row) -> Message:
        return Message(
            id=r["id"],
            chat_id=r["chat_id"],
            ordinal=r["ordinal"],
            role=r["role"],
            swipes=json.loads(r["swipes"]),
            swipe_meta=json.loads(r["swipe_meta"]),
            swipe_id=r["swipe_id"],
            created_at=r["created_at"],
        )

    def messages(self, chat_id: str) -> list[Message]:
        with self._lock:
            rows = self._db.execute("SELECT * FROM messages WHERE chat_id=? ORDER BY ordinal", (chat_id,)).fetchall()
        return [self._row_to_message(r) for r in rows]

    def get_message(self, message_id: str) -> Message | None:
        with self._lock:
            r = self._db.execute("SELECT * FROM messages WHERE id=?", (message_id,)).fetchone()
        return self._row_to_message(r) if r else None

    def add_message(self, chat_id: str, role: str, text: str, meta: dict[str, Any] | None = None) -> Message:
        now = time.time()
        mid = new_id()
        with self._lock:
            row = self._db.execute("SELECT COALESCE(MAX(ordinal), -1) + 1 AS n FROM messages WHERE chat_id=?", (chat_id,)).fetchone()
            self._db.execute(
                "INSERT INTO messages(id, chat_id, ordinal, role, swipes, swipe_meta, swipe_id, created_at) VALUES(?,?,?,?,?,?,0,?)",
                (mid, chat_id, row["n"], role, json.dumps([text]), json.dumps([meta or {}]), now),
            )
        self.touch_chat(chat_id)
        return self.get_message(mid)  # type: ignore[return-value]

    def set_swipe(self, message_id: str, index: int, text: str, meta: dict[str, Any] | None = None) -> Message:
        """Replace (index < len) or append (index == len) a swipe and select it."""
        msg = self.get_message(message_id)
        if msg is None:
            raise KeyError(message_id)
        swipes, metas = list(msg.swipes), list(msg.swipe_meta)
        while len(metas) < len(swipes):
            metas.append({})
        if index >= len(swipes):
            swipes.append(text)
            metas.append(meta or {})
            index = len(swipes) - 1
        else:
            swipes[index] = text
            if meta is not None:
                metas[index] = meta
        with self._lock:
            self._db.execute(
                "UPDATE messages SET swipes=?, swipe_meta=?, swipe_id=? WHERE id=?",
                (json.dumps(swipes), json.dumps(metas), index, message_id),
            )
        return self.get_message(message_id)  # type: ignore[return-value]

    def select_swipe(self, message_id: str, index: int) -> Message:
        msg = self.get_message(message_id)
        if msg is None:
            raise KeyError(message_id)
        index = max(0, min(index, len(msg.swipes) - 1))
        with self._lock:
            self._db.execute("UPDATE messages SET swipe_id=? WHERE id=?", (index, message_id))
        return self.get_message(message_id)  # type: ignore[return-value]

    def delete_message(self, message_id: str) -> None:
        with self._lock:
            self._db.execute("DELETE FROM messages WHERE id=?", (message_id,))

    # -- workbench: regex scripts, quick replies, groups, databank -----
    def list_regex_scripts(self) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._db.execute("SELECT * FROM regex_scripts ORDER BY sort_order ASC, created_at ASC").fetchall()
        return [
            {
                "id": r["id"],
                "name": r["name"],
                "enabled": bool(r["enabled"]),
                "find_regex": r["find_regex"],
                "replace_string": r["replace_string"],
                "placement": json.loads(r["placement_json"] or '["ai_output"]'),
                "min_depth": int(r["min_depth"]),
                "max_depth": int(r["max_depth"]),
                "trim_strings": json.loads(r["trim_json"] or "[]"),
                "sort_order": int(r["sort_order"]),
            }
            for r in rows
        ]

    def save_regex_script(
        self,
        *,
        name: str,
        find_regex: str,
        replace_string: str = "",
        placement: list[str] | None = None,
        enabled: bool = True,
        min_depth: int = 0,
        max_depth: int = 0,
        trim_strings: list[str] | None = None,
        script_id: str | None = None,
    ) -> str:
        now = time.time()
        sid = script_id or new_id()
        places = json.dumps(placement or ["ai_output"], ensure_ascii=False)
        trims = json.dumps(trim_strings or [], ensure_ascii=False)
        with self._lock:
            cur = self._db.execute("SELECT id FROM regex_scripts WHERE id=?", (sid,)).fetchone()
            if cur:
                self._db.execute(
                    "UPDATE regex_scripts SET name=?, enabled=?, find_regex=?, replace_string=?, placement_json=?, min_depth=?, max_depth=?, trim_json=?, updated_at=? WHERE id=?",
                    (name[:120], int(enabled), find_regex[:500], replace_string, places, min_depth, max_depth, trims, now, sid),
                )
            else:
                self._db.execute(
                    "INSERT INTO regex_scripts(id, name, enabled, find_regex, replace_string, placement_json, min_depth, max_depth, trim_json, sort_order, created_at, updated_at) VALUES(?,?,?,?,?,?,?,?,?,0,?,?)",
                    (sid, name[:120], int(enabled), find_regex[:500], replace_string, places, min_depth, max_depth, trims, now, now),
                )
        return sid

    def delete_regex_script(self, script_id: str) -> None:
        with self._lock:
            self._db.execute("DELETE FROM regex_scripts WHERE id=?", (script_id,))

    def list_quick_replies(self) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._db.execute("SELECT * FROM quick_replies ORDER BY sort_order ASC, created_at ASC").fetchall()
        return [
            {
                "id": r["id"],
                "label": r["label"],
                "command": r["command"],
                "icon": r["icon"],
                "enabled": bool(r["enabled"]),
            }
            for r in rows
        ]

    def save_quick_reply(
        self,
        *,
        label: str,
        command: str,
        icon: str = "",
        enabled: bool = True,
        reply_id: str | None = None,
    ) -> str:
        now = time.time()
        rid = reply_id or new_id()
        with self._lock:
            cur = self._db.execute("SELECT id FROM quick_replies WHERE id=?", (rid,)).fetchone()
            if cur:
                self._db.execute(
                    "UPDATE quick_replies SET label=?, command=?, icon=?, enabled=?, updated_at=? WHERE id=?",
                    (label[:80], command[:4000], icon[:16], int(enabled), now, rid),
                )
            else:
                self._db.execute(
                    "INSERT INTO quick_replies(id, label, command, icon, enabled, sort_order, created_at, updated_at) VALUES(?,?,?,?,?,0,?,?)",
                    (rid, label[:80], command[:4000], icon[:16], int(enabled), now, now),
                )
        return rid

    def delete_quick_reply(self, reply_id: str) -> None:
        with self._lock:
            self._db.execute("DELETE FROM quick_replies WHERE id=?", (reply_id,))

    def list_groups(self) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._db.execute("SELECT * FROM groups ORDER BY updated_at DESC").fetchall()
        return [
            {
                "id": r["id"],
                "name": r["name"],
                "member_ids": json.loads(r["member_ids_json"] or "[]"),
                "muted_ids": json.loads(r["muted_ids_json"] or "[]"),
                "activation_strategy": r["activation_strategy"],
                "allow_self_responses": bool(r["allow_self_responses"]),
                "chat_id": r["chat_id"],
            }
            for r in rows
        ]

    def get_group(self, group_id: str) -> dict[str, Any] | None:
        return next((g for g in self.list_groups() if g["id"] == group_id), None)

    def get_group_for_chat(self, chat_id: str) -> dict[str, Any] | None:
        if not chat_id:
            return None
        return next((g for g in self.list_groups() if g.get("chat_id") == chat_id), None)

    def save_group(
        self,
        *,
        name: str,
        member_ids: list[str],
        muted_ids: list[str] | None = None,
        activation_strategy: str = "natural",
        allow_self_responses: bool = False,
        chat_id: str = "",
        group_id: str | None = None,
    ) -> str:
        now = time.time()
        gid = group_id or new_id()
        mems = json.dumps(list(member_ids), ensure_ascii=False)
        mutes = json.dumps(list(muted_ids or []), ensure_ascii=False)
        with self._lock:
            cur = self._db.execute("SELECT id, chat_id FROM groups WHERE id=?", (gid,)).fetchone()
            if cur:
                final_chat = chat_id or cur["chat_id"] or ""
                self._db.execute(
                    "UPDATE groups SET name=?, member_ids_json=?, muted_ids_json=?, activation_strategy=?, allow_self_responses=?, chat_id=?, updated_at=? WHERE id=?",
                    (name[:120], mems, mutes, activation_strategy, int(allow_self_responses), final_chat, now, gid),
                )
            else:
                self._db.execute(
                    "INSERT INTO groups(id, name, member_ids_json, muted_ids_json, activation_strategy, allow_self_responses, chat_id, created_at, updated_at) VALUES(?,?,?,?,?,?,?,?,?)",
                    (gid, name[:120], mems, mutes, activation_strategy, int(allow_self_responses), chat_id, now, now),
                )
        return gid

    def delete_group(self, group_id: str) -> None:
        with self._lock:
            self._db.execute("DELETE FROM groups WHERE id=?", (group_id,))

    def list_databank_docs(self, include_chunks: bool = False) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._db.execute("SELECT * FROM databank_docs ORDER BY updated_at DESC").fetchall()
        out: list[dict[str, Any]] = []
        for r in rows:
            chunks = json.loads(r["chunks_json"] or "[]")
            item: dict[str, Any] = {
                "id": r["id"],
                "name": r["name"],
                "scope": r["scope"],
                "scope_id": r["scope_id"],
                "enabled": bool(r["enabled"]),
                "chunk_count": len(chunks),
                "char_count": len(r["content"] or ""),
                "created_at": r["created_at"],
            }
            if include_chunks:
                item["chunks"] = chunks
            out.append(item)
        return out

    def save_databank_doc(
        self,
        *,
        name: str,
        content: str,
        chunks: list[dict[str, Any]],
        scope: str = "global",
        scope_id: str = "",
        enabled: bool = True,
    ) -> str:
        now = time.time()
        did = new_id()
        with self._lock:
            self._db.execute(
                "INSERT INTO databank_docs(id, name, scope, scope_id, enabled, content, chunks_json, created_at, updated_at) VALUES(?,?,?,?,?,?,?,?,?)",
                (did, name[:160], scope, scope_id, int(enabled), content[:500_000], json.dumps(chunks, ensure_ascii=False), now, now),
            )
        return did

    def toggle_databank_doc(self, doc_id: str, enabled: bool) -> None:
        with self._lock:
            self._db.execute("UPDATE databank_docs SET enabled=?, updated_at=? WHERE id=?", (int(enabled), time.time(), doc_id))

    def delete_databank_doc(self, doc_id: str) -> None:
        with self._lock:
            self._db.execute("DELETE FROM databank_docs WHERE id=?", (doc_id,))

    def list_presets(self) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._db.execute("SELECT * FROM presets ORDER BY updated_at DESC").fetchall()
        return [
            {
                "id": r["id"],
                "name": r["name"],
                "kind": r["kind"],
                "data": json.loads(r["data_json"] or "{}"),
                "created_at": r["created_at"],
                "updated_at": r["updated_at"],
            }
            for r in rows
        ]

    def get_preset(self, preset_id: str) -> dict[str, Any] | None:
        with self._lock:
            r = self._db.execute("SELECT * FROM presets WHERE id=?", (preset_id,)).fetchone()
        if r is None:
            return None
        return {
            "id": r["id"],
            "name": r["name"],
            "kind": r["kind"],
            "data": json.loads(r["data_json"] or "{}"),
            "created_at": r["created_at"],
            "updated_at": r["updated_at"],
        }

    def save_preset(
        self,
        *,
        name: str,
        data: dict[str, Any],
        kind: str = "chat_completion",
        preset_id: str | None = None,
    ) -> str:
        now = time.time()
        pid = preset_id or new_id()
        clean_name = (name or "Preset").strip()[:120] or "Preset"
        encoded = json.dumps(data or {}, ensure_ascii=False)
        with self._lock:
            exists = self._db.execute("SELECT 1 FROM presets WHERE id=?", (pid,)).fetchone()
            if exists:
                self._db.execute(
                    "UPDATE presets SET name=?, kind=?, data_json=?, updated_at=? WHERE id=?",
                    (clean_name, kind, encoded, now, pid),
                )
            else:
                self._db.execute(
                    "INSERT INTO presets(id, name, kind, data_json, created_at, updated_at) VALUES(?,?,?,?,?,?)",
                    (pid, clean_name, kind, encoded, now, now),
                )
        return pid

    def delete_preset(self, preset_id: str) -> None:
        with self._lock:
            self._db.execute("DELETE FROM presets WHERE id=?", (preset_id,))

    def list_themes(self) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._db.execute("SELECT * FROM themes ORDER BY updated_at DESC").fetchall()
        return [
            {
                "id": r["id"],
                "name": r["name"],
                "builtin": False,
                "data": json.loads(r["data_json"] or "{}"),
                "warnings": [],
                "created_at": r["created_at"],
                "updated_at": r["updated_at"],
            }
            for r in rows
        ]

    def get_theme(self, theme_id: str) -> dict[str, Any] | None:
        with self._lock:
            r = self._db.execute("SELECT * FROM themes WHERE id=?", (theme_id,)).fetchone()
        if r is None:
            return None
        return {
            "id": r["id"],
            "name": r["name"],
            "builtin": False,
            "data": json.loads(r["data_json"] or "{}"),
            "warnings": [],
            "created_at": r["created_at"],
            "updated_at": r["updated_at"],
        }

    def save_theme(
        self,
        *,
        name: str,
        data: dict[str, Any],
        theme_id: str | None = None,
    ) -> str:
        now = time.time()
        tid = theme_id or new_id()
        clean_name = (name or "Theme").strip()[:120] or "Theme"
        encoded = json.dumps(data or {}, ensure_ascii=False)
        with self._lock:
            exists = self._db.execute("SELECT 1 FROM themes WHERE id=?", (tid,)).fetchone()
            if exists:
                self._db.execute(
                    "UPDATE themes SET name=?, data_json=?, updated_at=? WHERE id=?",
                    (clean_name, encoded, now, tid),
                )
            else:
                self._db.execute(
                    "INSERT INTO themes(id, name, data_json, created_at, updated_at) VALUES(?,?,?,?,?)",
                    (tid, clean_name, encoded, now, now),
                )
        return tid

    def delete_theme(self, theme_id: str) -> None:
        with self._lock:
            self._db.execute("DELETE FROM themes WHERE id=?", (theme_id,))


__all__ = ["Store", "Message", "new_id"]
