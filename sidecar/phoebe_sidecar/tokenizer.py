"""Model-aware token counting for OpenAI (tiktoken), Llama, Qwen, Gemma/Gemini, DeepSeek, and Claude."""

from __future__ import annotations

import math
import os
import re
from functools import lru_cache
from pathlib import Path
from typing import Any

_ASCII_WORD_RE = re.compile(r"[A-Za-z]+")
_DIGIT_RE = re.compile(r"\d")
_CJK_RE = re.compile(r"[\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff\uac00-\ud7af]")
_PUNCT_RE = re.compile(r"[^\w\s\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff\uac00-\ud7af]")
_NEWLINE_RE = re.compile(r"\n")

_CALIBRATED_META: dict[str, tuple[str, float, float, float]] = {
    # family: (label, chars_per_word_piece, cjk_tokens_per_char, punct_weight)
    "llama2-sp": ("sentencepiece:llama-mistral", 3.4, 0.78, 0.75),
    "qwen": ("bpe:qwen-151k", 3.9, 0.65, 0.65),
    "gemma-gemini": ("sentencepiece:gemini-gemma-256k", 4.1, 0.68, 0.65),
    "deepseek": ("bpe:deepseek-128k", 3.85, 0.68, 0.65),
    "claude": ("bpe:claude", 3.75, 0.75, 0.70),
}


def detect_tokenizer_family(model: str = "") -> str:
    """Infer the tokenizer family for ``model`` (supports OpenAI, Llama, Mistral, Qwen, Gemma/Gemini, DeepSeek, Claude)."""
    low = (model or "").lower()
    if any(k in low for k in ("llama-3", "llama3", "llama_3")):
        return "llama3"
    if any(k in low for k in ("llama-2", "llama2", "llama_2", "mistral", "mixtral", "codestral", "devstral", "solar", "yi-")):
        return "llama2-sp"
    if any(k in low for k in ("qwen", "qwq")):
        return "qwen"
    if any(k in low for k in ("gemma", "gemini")):
        return "gemma-gemini"
    if "deepseek" in low:
        return "deepseek"
    if any(k in low for k in ("claude", "anthropic")):
        return "claude"
    if any(k in low for k in ("gpt-4o", "gpt-4.1", "gpt-5", "o1", "o3", "o4")):
        return "openai-o200k"
    return "openai-cl100k"


def encoding_for_model(model: str = "") -> str:
    family = detect_tokenizer_family(model)
    if family == "openai-o200k":
        return "o200k_base"
    return "cl100k_base"


@lru_cache(maxsize=4)
def _load_encoding(name: str) -> Any:
    try:
        import tiktoken  # type: ignore[import-not-found]

        return tiktoken.get_encoding(name)
    except Exception:
        return None


@lru_cache(maxsize=8)
def load_local_tokenizer(path: str) -> Any:
    """Lazily load an exact local HuggingFace ``tokenizer.json`` or SentencePiece ``.model`` file if available."""
    clean = (path or "").strip()
    if not clean:
        return None
    p = Path(clean)
    if not p.is_file():
        return None
    suffix = p.suffix.lower()
    if suffix == ".json":
        try:
            from tokenizers import Tokenizer  # type: ignore[import-not-found]

            return ("hf", Tokenizer.from_file(str(p)))
        except Exception:
            return None
    if suffix in (".model", ".spm"):
        try:
            import sentencepiece as spm  # type: ignore[import-not-found]

            proc = spm.SentencePieceProcessor(model_file=str(p))
            return ("spm", proc)
        except Exception:
            return None
    return None


def _resolve_local_path(tokenizer_path: str = "") -> str:
    return (tokenizer_path or os.environ.get("PHOEBE_TOKENIZER_PATH") or "").strip()


def _count_calibrated(text: str, family: str) -> int:
    _label, word_chars, cjk_ratio, punct_w = _CALIBRATED_META.get(
        family, ("calibrated", 3.8, 0.72, 0.70)
    )
    tokens = 0.0
    for m in _ASCII_WORD_RE.finditer(text):
        tokens += max(1, math.ceil(len(m.group(0)) / word_chars))
    tokens += len(_DIGIT_RE.findall(text))
    tokens += len(_CJK_RE.findall(text)) * cjk_ratio
    tokens += len(_PUNCT_RE.findall(text)) * punct_w
    tokens += len(_NEWLINE_RE.findall(text)) * 0.5
    if family.startswith("sentencepiece") or family in ("llama2-sp", "gemma-gemini"):
        tokens += 0.5  # leading SentencePiece word-boundary / BOS adjustment
    return max(1, int(math.ceil(tokens)))


def tokenizer_name(model: str = "", tokenizer_path: str = "") -> str:
    local_p = _resolve_local_path(tokenizer_path)
    if local_p and load_local_tokenizer(local_p) is not None:
        return f"local:{Path(local_p).name}"
    family = detect_tokenizer_family(model)
    if family in ("openai-o200k", "openai-cl100k"):
        enc_name = encoding_for_model(model)
        if _load_encoding(enc_name) is not None:
            return f"tiktoken:{enc_name}"
        return "estimate"
    if family == "llama3":
        return "llama3:tiktoken-128k" if _load_encoding("cl100k_base") is not None else "llama3:calibrated"
    meta = _CALIBRATED_META.get(family)
    return meta[0] if meta else "estimate"


def count_tokens(text: str, model: str = "", tokenizer_path: str = "") -> int:
    if not text:
        return 0
    local_p = _resolve_local_path(tokenizer_path)
    if local_p:
        loaded = load_local_tokenizer(local_p)
        if loaded is not None:
            kind, handle = loaded
            try:
                if kind == "hf":
                    return max(1, len(handle.encode(text).ids))
                if kind == "spm":
                    return max(1, len(handle.encode(text)))
            except Exception:
                pass
    family = detect_tokenizer_family(model)
    if family in ("openai-o200k", "openai-cl100k", "llama3"):
        enc = _load_encoding(encoding_for_model(model))
        if enc is not None:
            try:
                return max(1, len(enc.encode(text, disallowed_special=())))
            except Exception:
                pass
        if family == "llama3":
            return _count_calibrated(text, "qwen")
        return max(1, len(text) // 4 + 4)
    return _count_calibrated(text, family)


def count_message_tokens(role: str, content: str, model: str = "", tokenizer_path: str = "") -> int:
    """Count chat-completion per-message tokens (content + 4 framing tokens)."""
    if not content and not role:
        return 4
    return count_tokens(content, model, tokenizer_path=tokenizer_path) + 4


__all__ = [
    "detect_tokenizer_family",
    "load_local_tokenizer",
    "encoding_for_model",
    "tokenizer_name",
    "count_tokens",
    "count_message_tokens",
]
