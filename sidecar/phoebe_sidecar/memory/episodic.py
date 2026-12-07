"""Long-term episodic memory store backed by LanceDB (with offline local-cosine fallback)."""

from __future__ import annotations

import json
import logging
import math
import threading
import time
import uuid
from pathlib import Path
from typing import Any

from .embeddings import EMBEDDING_DIM, embed_text

logger = logging.getLogger("phoebe.sidecar.memory")


def _cosine(a: list[float], b: list[float]) -> float:
    if not a or not b or len(a) != len(b):
        return 0.0
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    if na <= 0.0 or nb <= 0.0:
        return 0.0
    return dot / (na * nb)


def _escape_sql(val: str) -> str:
    return (val or "").replace("'", "''")


class EpisodicMemoryStore:
    """Stores and retrieves semantic chat episodes per character across sessions."""

    def __init__(self, data_dir: Path) -> None:
        self.data_dir = Path(data_dir)
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._json_path = self.data_dir / "memory_episodes.json"
        self._lance_dir = self.data_dir / "memory.lance"
        self._lance_checked = False
        self._db: Any = None
        self._table: Any = None
        self._records: list[dict[str, Any]] | None = None

    @property
    def backend_name(self) -> str:
        if self._ensure_lance():
            return "lancedb"
        return "local-cosine"

    def _ensure_lance(self) -> Any:
        if self._lance_checked:
            return self._table
        self._lance_checked = True
        try:
            import lancedb  # type: ignore[import-not-found]
            import pyarrow as pa  # type: ignore[import-not-found]

            self._db = lancedb.connect(str(self._lance_dir))
            if "episodes" in self._db.table_names():
                self._table = self._db.open_table("episodes")
            else:
                schema = pa.schema(
                    [
                        pa.field("id", pa.string()),
                        pa.field("character_id", pa.string()),
                        pa.field("chat_id", pa.string()),
                        pa.field("message_id", pa.string()),
                        pa.field("text", pa.string()),
                        pa.field("summary", pa.string()),
                        pa.field("created_at", pa.float64()),
                        pa.field("vector", pa.list_(pa.float32(), EMBEDDING_DIM)),
                    ]
                )
                self._table = self._db.create_table("episodes", schema=schema)
            return self._table
        except Exception:
            self._table = None
            return None

    def _load_json(self) -> list[dict[str, Any]]:
        if self._records is not None:
            return self._records
        if self._json_path.is_file():
            try:
                data = json.loads(self._json_path.read_text(encoding="utf-8"))
                if isinstance(data, list):
                    self._records = [r for r in data if isinstance(r, dict)]
                    return self._records
            except Exception:
                pass
        self._records = []
        return self._records

    def _save_json(self, records: list[dict[str, Any]]) -> None:
        self._records = records
        tmp = self._json_path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(records, ensure_ascii=False), encoding="utf-8")
        tmp.replace(self._json_path)

    def _public_view(self, row: dict[str, Any], score: float | None = None) -> dict[str, Any]:
        out: dict[str, Any] = {
            "id": str(row.get("id", "")),
            "character_id": str(row.get("character_id", "")),
            "chat_id": str(row.get("chat_id", "")),
            "message_id": str(row.get("message_id", "")),
            "text": str(row.get("text", "")),
            "summary": str(row.get("summary", "")),
            "created_at": float(row.get("created_at", 0.0)),
        }
        if score is not None:
            out["score"] = round(float(score), 4)
        return out

    def add_episode(
        self,
        character_id: str,
        chat_id: str,
        message_id: str,
        text: str,
        summary: str = "",
        created_at: float | None = None,
        embedding_model: str = "",
        api_base: str = "",
        api_key: str = "",
    ) -> dict[str, Any] | None:
        clean = (text or "").strip()
        if len(clean) < 12:
            return None
        clean = clean[:4000]
        rec_id = uuid.uuid4().hex
        ts = float(created_at if created_at is not None else time.time())
        vec = embed_text(clean, model=embedding_model, api_base=api_base, api_key=api_key)
        row = {
            "id": rec_id,
            "character_id": character_id,
            "chat_id": chat_id,
            "message_id": message_id,
            "text": clean,
            "summary": (summary or clean[:220]).strip(),
            "created_at": ts,
            "vector": vec,
        }
        with self._lock:
            table = self._ensure_lance()
            if table is not None and len(vec) == EMBEDDING_DIM:
                try:
                    if message_id:
                        table.delete(f"message_id = '{_escape_sql(message_id)}'")
                    table.add([row])
                    return self._public_view(row)
                except Exception as exc:
                    logger.warning("LanceDB insert failed; falling back to local index: %s", exc)
            records = self._load_json()
            if message_id:
                records = [r for r in records if r.get("message_id") != message_id]
            records.append(row)
            if len(records) > 5000:
                records = records[-5000:]
            self._save_json(records)
            return self._public_view(row)

    def search(
        self,
        query: str,
        character_id: str | None = None,
        limit: int = 4,
        exclude_chat_id: str | None = None,
        exclude_message_ids: set[str] | None = None,
        embedding_model: str = "",
        api_base: str = "",
        api_key: str = "",
    ) -> list[dict[str, Any]]:
        clean_q = (query or "").strip()
        if not clean_q or limit <= 0:
            return []
        q_vec = embed_text(clean_q, model=embedding_model, api_base=api_base, api_key=api_key)
        excluded_ids = exclude_message_ids or set()
        with self._lock:
            table = self._ensure_lance()
            if table is not None and len(q_vec) == EMBEDDING_DIM:
                try:
                    search_q = table.search(q_vec)
                    if character_id:
                        search_q = search_q.where(f"character_id = '{_escape_sql(character_id)}'")
                    rows = search_q.limit(max(limit * 4, 16)).to_list()
                    hits: list[dict[str, Any]] = []
                    for r in rows:
                        if exclude_chat_id and r.get("chat_id") == exclude_chat_id and r.get("message_id") in excluded_ids:
                            continue
                        if r.get("message_id") in excluded_ids:
                            continue
                        dist = float(r.get("_distance", 0.0))
                        score = max(0.0, 1.0 - dist / 2.0)
                        if score < 0.05:
                            continue
                        hits.append(self._public_view(r, score=score))
                        if len(hits) >= limit:
                            break
                    return hits
                except Exception as exc:
                    logger.warning("LanceDB search failed; falling back to local index: %s", exc)

            records = self._load_json()
            scored: list[tuple[float, dict[str, Any]]] = []
            for r in records:
                if character_id and r.get("character_id") != character_id:
                    continue
                if exclude_chat_id and r.get("chat_id") == exclude_chat_id and r.get("message_id") in excluded_ids:
                    continue
                if r.get("message_id") in excluded_ids:
                    continue
                sim = _cosine(q_vec, r.get("vector") or [])
                if sim >= 0.05:
                    scored.append((sim, r))
            scored.sort(key=lambda pair: (-pair[0], -float(pair[1].get("created_at", 0.0))))
            return [self._public_view(r, score=s) for s, r in scored[:limit]]

    def list_episodes(self, character_id: str | None = None, limit: int = 50) -> list[dict[str, Any]]:
        with self._lock:
            table = self._ensure_lance()
            if table is not None:
                try:
                    arrow_tbl = table.to_arrow()
                    rows = arrow_tbl.to_pylist()
                    if character_id:
                        rows = [r for r in rows if r.get("character_id") == character_id]
                    rows.sort(key=lambda r: -float(r.get("created_at", 0.0)))
                    return [self._public_view(r) for r in rows[:limit]]
                except Exception:
                    pass
            rows = self._load_json()
            if character_id:
                rows = [r for r in rows if r.get("character_id") == character_id]
            rows = sorted(rows, key=lambda r: -float(r.get("created_at", 0.0)))
            return [self._public_view(r) for r in rows[:limit]]

    def delete_episode(self, memory_id: str) -> bool:
        with self._lock:
            table = self._ensure_lance()
            if table is not None:
                try:
                    table.delete(f"id = '{_escape_sql(memory_id)}'")
                    return True
                except Exception:
                    pass
            records = self._load_json()
            filtered = [r for r in records if r.get("id") != memory_id]
            if len(filtered) != len(records):
                self._save_json(filtered)
                return True
            return False

    def clear(self, character_id: str | None = None) -> None:
        with self._lock:
            table = self._ensure_lance()
            if table is not None:
                try:
                    if character_id:
                        table.delete(f"character_id = '{_escape_sql(character_id)}'")
                    else:
                        self._db.drop_table("episodes")
                        self._lance_checked = False
                        self._table = None
                except Exception:
                    pass
            records = self._load_json()
            if character_id:
                records = [r for r in records if r.get("character_id") != character_id]
            else:
                records = []
            self._save_json(records)

    def count(self, character_id: str | None = None) -> int:
        with self._lock:
            table = self._ensure_lance()
            if table is not None:
                try:
                    rows = table.to_arrow().to_pylist()
                    if character_id:
                        return sum(1 for r in rows if r.get("character_id") == character_id)
                    return len(rows)
                except Exception:
                    pass
            records = self._load_json()
            if character_id:
                return sum(1 for r in records if r.get("character_id") == character_id)
            return len(records)


__all__ = ["EpisodicMemoryStore"]
