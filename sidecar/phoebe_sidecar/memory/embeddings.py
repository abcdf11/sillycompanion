"""Embedding helpers for episodic memory (optional LiteLLM embeddings + deterministic offline fallback)."""

from __future__ import annotations

import hashlib
import math
import re
from typing import Any

EMBEDDING_DIM = 384
_TOKEN_RE = re.compile(r"[a-z0-9_]+")


def local_hash_embed(text: str, dim: int = EMBEDDING_DIM) -> list[float]:
    """Produce a normalized deterministic semantic hash vector from words and character trigrams."""
    vec = [0.0] * dim
    low = (text or "").strip().lower()
    if not low:
        return vec

    tokens = _TOKEN_RE.findall(low)
    for tok in tokens:
        idx = int.from_bytes(hashlib.blake2b(tok.encode("utf-8"), digest_size=4).digest(), "little") % dim
        vec[idx] += 2.0
        if len(tok) >= 3:
            for i in range(len(tok) - 2):
                tri = tok[i : i + 3]
                t_idx = int.from_bytes(hashlib.blake2b(tri.encode("utf-8"), digest_size=4).digest(), "little") % dim
                vec[t_idx] += 0.6

    norm = math.sqrt(sum(v * v for v in vec))
    if norm > 0.0:
        return [v / norm for v in vec]
    return vec


def embed_text(
    text: str,
    model: str = "",
    api_base: str = "",
    api_key: str = "",
) -> list[float]:
    """Return an embedding vector via LiteLLM when configured, otherwise local_hash_embed."""
    clean = (text or "").strip()
    if not clean:
        return [0.0] * EMBEDDING_DIM
    if model.strip():
        try:
            import litellm

            kw: dict[str, Any] = {"model": model.strip(), "input": [clean]}
            if api_base.strip():
                kw["api_base"] = api_base.strip()
            if api_key.strip():
                kw["api_key"] = api_key.strip()
            resp = litellm.embedding(**kw)
            data = resp.get("data") if isinstance(resp, dict) else getattr(resp, "data", None)
            if data and len(data) > 0:
                first = data[0]
                emb = first.get("embedding") if isinstance(first, dict) else getattr(first, "embedding", None)
                if isinstance(emb, list) and emb:
                    vals = [float(x) for x in emb]
                    norm = math.sqrt(sum(v * v for v in vals))
                    return [v / norm for v in vals] if norm > 0.0 else vals
        except Exception:
            pass
    return local_hash_embed(clean)


__all__ = ["EMBEDDING_DIM", "local_hash_embed", "embed_text"]
