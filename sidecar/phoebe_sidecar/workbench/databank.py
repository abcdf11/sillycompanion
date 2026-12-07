"""Data Bank (File RAG): chunks uploaded files and performs scoped semantic search."""

from __future__ import annotations

import math
from typing import Any

from ..memory.embeddings import embed_text


def chunk_text(content: str, *, chunk_chars: int = 800, overlap: int = 120) -> list[str]:
    clean = (content or "").replace("\r\n", "\n").strip()
    if not clean:
        return []
    if len(clean) <= chunk_chars:
        return [clean]
    chunks: list[str] = []
    start = 0
    step = max(120, chunk_chars - overlap)
    while start < len(clean):
        part = clean[start : start + chunk_chars].strip()
        if part:
            chunks.append(part)
        if start + chunk_chars >= len(clean):
            break
        start += step
    return chunks


def _cosine(a: list[float], b: list[float]) -> float:
    if not a or not b or len(a) != len(b):
        return 0.0
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    return (dot / (na * nb)) if (na > 0.0 and nb > 0.0) else 0.0


def build_chunk_records(
    content: str,
    *,
    embedding_model: str = "",
    api_base: str = "",
    api_key: str = "",
) -> list[dict[str, Any]]:
    chunks = chunk_text(content)
    return [
        {
            "text": ch,
            "vector": embed_text(ch, model=embedding_model, api_base=api_base, api_key=api_key),
        }
        for ch in chunks
    ]


def search_databank(
    query: str,
    docs: list[dict[str, Any]],
    *,
    character_id: str | None = None,
    chat_id: str | None = None,
    limit: int = 4,
    embedding_model: str = "",
    api_base: str = "",
    api_key: str = "",
) -> list[dict[str, Any]]:
    clean_q = (query or "").strip()
    if not clean_q or not docs or limit <= 0:
        return []
    q_vec = embed_text(clean_q, model=embedding_model, api_base=api_base, api_key=api_key)
    scored: list[tuple[float, dict[str, Any]]] = []

    for doc in docs:
        if not doc.get("enabled", True):
            continue
        scope = str(doc.get("scope") or "global")
        scope_id = str(doc.get("scope_id") or "")
        if scope == "character" and scope_id != (character_id or ""):
            continue
        if scope == "chat" and scope_id != (chat_id or ""):
            continue
        for idx, ch in enumerate(doc.get("chunks") or []):
            vec = ch.get("vector") or []
            sim = _cosine(q_vec, vec)
            if sim >= 0.05:
                scored.append(
                    (
                        sim,
                        {
                            "doc_id": doc["id"],
                            "name": doc["name"],
                            "scope": scope,
                            "chunk_index": idx,
                            "score": round(sim, 4),
                            "text": str(ch.get("text") or ""),
                        },
                    )
                )

    scored.sort(key=lambda pair: -pair[0])
    return [item for _, item in scored[:limit]]


__all__ = ["chunk_text", "build_chunk_records", "search_databank"]
