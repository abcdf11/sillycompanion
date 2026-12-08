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

from .embeddings import EMBEDDING_DIM, embed_text, local_hash_embed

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
            return self._store_row(row)

    def _store_row(self, row: dict[str, Any]) -> dict[str, Any]:
        """Insert ``row`` (caller holds the lock), replacing any older copy of its message.

        A message re-embedded in another vector space moves between LanceDB (fallback-size
        vectors) and the local index, so the old copy is removed from both.
        """
        message_id = row.get("message_id") or ""
        row_id = row.get("id") or ""
        vec = row.get("vector") or []
        table = self._ensure_lance()
        if table is not None:
            try:
                if message_id:
                    table.delete(f"message_id = '{_escape_sql(message_id)}'")
                if row_id:
                    table.delete(f"id = '{_escape_sql(row_id)}'")
            except Exception as exc:
                logger.warning("LanceDB delete failed: %s", exc)
        records = self._load_json()
        if message_id or row_id:
            kept = [
                r for r in records
                if not ((message_id and r.get("message_id") == message_id) or (row_id and r.get("id") == row_id))
            ]
            if len(kept) != len(records):
                records = kept
                self._save_json(records)
        if table is not None and len(vec) == EMBEDDING_DIM:
            try:
                table.add([row])
                return self._public_view(row)
            except Exception as exc:
                logger.warning("LanceDB insert failed; falling back to local index: %s", exc)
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
        # Memories can hold vectors from two spaces: the configured embedding model and the
        # offline hash fallback (used before a model was set, or while its server was down).
        # Compare each memory with a query vector from its own space so none become invisible.
        q_hash = q_vec if len(q_vec) == EMBEDDING_DIM else local_hash_embed(clean_q)
        if embedding_model.strip() and len(q_vec) != EMBEDDING_DIM:
            # The model is reachable now: re-embed memories saved with the offline fallback.
            self.upgrade_fallback_vectors(character_id, embedding_model, api_base, api_key)
        excluded_ids = exclude_message_ids or set()
        found: dict[str, tuple[float, dict[str, Any]]] = {}

        def keep(score: float, row: dict[str, Any]) -> None:
            key = str(row.get("id") or row.get("message_id") or id(row))
            if key not in found or found[key][0] < score:
                found[key] = (score, row)

        with self._lock:
            table = self._ensure_lance()
            if table is not None:
                try:
                    search_q = table.search(q_hash)
                    if character_id:
                        search_q = search_q.where(f"character_id = '{_escape_sql(character_id)}'")
                    rows = search_q.limit(max(limit * 4, 16)).to_list()
                    for r in rows:
                        if r.get("message_id") in excluded_ids:
                            continue
                        dist = float(r.get("_distance", 0.0))
                        score = max(0.0, 1.0 - dist / 2.0)
                        if score >= 0.05:
                            keep(score, r)
                except Exception as exc:
                    logger.warning("LanceDB search failed; using the local index only: %s", exc)

            for r in self._load_json():
                if character_id and r.get("character_id") != character_id:
                    continue
                if r.get("message_id") in excluded_ids:
                    continue
                vec = r.get("vector") or []
                if len(vec) == len(q_vec):
                    sim = _cosine(q_vec, vec)
                elif len(vec) == EMBEDDING_DIM:
                    sim = _cosine(q_hash, vec)
                else:
                    sim = 0.0  # vector from a different embedding model; reindex to recall it
                if sim >= 0.05:
                    keep(sim, r)

        ranked = sorted(found.values(), key=lambda pair: (-pair[0], -float(pair[1].get("created_at", 0.0))))
        return [self._public_view(r, score=sc) for sc, r in ranked[:limit]]

    def upgrade_fallback_vectors(
        self,
        character_id: str | None,
        embedding_model: str,
        api_base: str = "",
        api_key: str = "",
        limit: int = 16,
    ) -> int:
        """Re-embed up to ``limit`` fallback-vector memories with the configured model.

        Only applies when the model's vectors differ in size from the fallback, so the two
        spaces can be told apart. Returns how many memories were upgraded.
        """
        with self._lock:
            candidates: list[dict[str, Any]] = []
            table = self._ensure_lance()
            if table is not None:
                try:
                    q = table.search()
                    if character_id:
                        q = q.where(f"character_id = '{_escape_sql(character_id)}'")
                    candidates.extend(q.limit(limit).to_list())
                except Exception as exc:
                    logger.debug("LanceDB scan for fallback vectors failed: %s", exc)
            if len(candidates) < limit:
                for r in self._load_json():
                    if character_id and r.get("character_id") != character_id:
                        continue
                    if len(r.get("vector") or []) == EMBEDDING_DIM:
                        candidates.append(r)
                        if len(candidates) >= limit:
                            break
            upgraded = 0
            for r in candidates[:limit]:
                text = str(r.get("text") or "")
                vec = embed_text(text, model=embedding_model, api_base=api_base, api_key=api_key)
                if len(vec) == EMBEDDING_DIM:
                    break  # model unreachable again, or same size as the fallback: nothing to gain
                row = {
                    "id": str(r.get("id") or uuid.uuid4().hex),
                    "character_id": str(r.get("character_id") or ""),
                    "chat_id": str(r.get("chat_id") or ""),
                    "message_id": str(r.get("message_id") or "") or str(r.get("id") or ""),
                    "text": text,
                    "summary": str(r.get("summary") or ""),
                    "created_at": float(r.get("created_at") or 0.0),
                    "vector": vec,
                }
                self._store_row(row)
                upgraded += 1
            if upgraded:
                logger.info("Re-embedded %d fallback memories with %s.", upgraded, embedding_model)
            return upgraded

    def _all_rows(self, character_id: str | None = None) -> list[dict[str, Any]]:
        """Every memory from both stores (caller holds the lock).

        Fallback-size vectors live in LanceDB when it is installed; vectors from an
        embedding model of another size live in the local index, so read both.
        """
        rows: list[dict[str, Any]] = []
        table = self._ensure_lance()
        if table is not None:
            try:
                rows.extend(table.to_arrow().to_pylist())
            except Exception as exc:
                logger.debug("LanceDB read failed: %s", exc)
        rows.extend(self._load_json())
        if character_id:
            rows = [r for r in rows if r.get("character_id") == character_id]
        return rows

    def list_episodes(self, character_id: str | None = None, limit: int = 50) -> list[dict[str, Any]]:
        with self._lock:
            rows = sorted(self._all_rows(character_id), key=lambda r: -float(r.get("created_at", 0.0)))
            return [self._public_view(r) for r in rows[:limit]]

    def delete_episode(self, memory_id: str) -> bool:
        with self._lock:
            removed = False
            table = self._ensure_lance()
            if table is not None:
                try:
                    before = table.count_rows()
                    table.delete(f"id = '{_escape_sql(memory_id)}'")
                    removed = table.count_rows() < before
                except Exception as exc:
                    logger.debug("LanceDB delete failed: %s", exc)
            records = self._load_json()
            filtered = [r for r in records if r.get("id") != memory_id]
            if len(filtered) != len(records):
                self._save_json(filtered)
                removed = True
            return removed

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
            return len(self._all_rows(character_id))


__all__ = ["EpisodicMemoryStore"]
