"""Long-term episodic memory store (LanceDB + local semantic fallback)."""

from .embeddings import EMBEDDING_DIM, embed_text, local_hash_embed
from .episodic import EpisodicMemoryStore

__all__ = ["EMBEDDING_DIM", "EpisodicMemoryStore", "embed_text", "local_hash_embed"]
