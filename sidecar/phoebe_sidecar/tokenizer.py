"""Model-aware token counting via tiktoken with graceful fallback."""

from __future__ import annotations

from functools import lru_cache


def encoding_for_model(model: str = "") -> str:
    low = (model or "").lower()
    if any(k in low for k in ("gpt-4o", "gpt-4.1", "o1", "o3", "o4")):
        return "o200k_base"
    return "cl100k_base"


@lru_cache(maxsize=4)
def _load_encoding(name: str):
    try:
        import tiktoken  # type: ignore[import-not-found]

        return tiktoken.get_encoding(name)
    except Exception:
        return None


def tokenizer_name(model: str = "") -> str:
    enc_name = encoding_for_model(model)
    if _load_encoding(enc_name) is not None:
        return f"tiktoken:{enc_name}"
    return "estimate"


def count_tokens(text: str, model: str = "") -> int:
    if not text:
        return 0
    enc = _load_encoding(encoding_for_model(model))
    if enc is not None:
        try:
            return max(1, len(enc.encode(text, disallowed_special=())))
        except Exception:
            pass
    return max(1, len(text) // 4 + 4)


def count_message_tokens(role: str, content: str, model: str = "") -> int:
    """Estimate chat-completion per-message tokens (content + 4 framing tokens)."""
    if not content and not role:
        return 4
    return count_tokens(content, model) + 4


__all__ = [
    "encoding_for_model",
    "tokenizer_name",
    "count_tokens",
    "count_message_tokens",
]
