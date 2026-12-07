"""LLM access through LiteLLM: local (LM Studio, Ollama, llama.cpp) and cloud providers.

Model strings follow LiteLLM's ``provider/model`` convention, e.g.
``lm_studio/google/gemma-4-e4b``, ``ollama/llama3.1``, ``gemini/gemini-3.5-flash``,
``openrouter/...``, ``anthropic/claude-...``. OpenAI-compatible local servers use
``openai/<model>`` with ``api_base``.

SillyTavern-style samplers are passed through; ones a provider does not understand are
dropped by LiteLLM (``drop_params``) or sent as ``extra_body`` for OpenAI-compatible
backends that accept them (min_p, top_k, repetition_penalty).
"""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass
from typing import Any, AsyncIterator

logger = logging.getLogger("phoebe.sidecar.llm")

_EXTRA_BODY_SAMPLERS = ("min_p", "top_k", "repetition_penalty", "typical_p", "top_a")


@dataclass
class LlmSettings:
    model: str = "lm_studio/google/gemma-4-e4b"
    api_base: str = "http://127.0.0.1:1234/v1"
    api_key: str = ""
    temperature: float = 0.9
    top_p: float = 1.0
    max_tokens: int = 400
    frequency_penalty: float = 0.0
    presence_penalty: float = 0.0
    min_p: float = 0.0
    top_k: int = 0
    repetition_penalty: float = 1.0
    stop: tuple[str, ...] = ()

    @classmethod
    def from_settings(cls, s: dict[str, Any]) -> "LlmSettings":
        fields = {k: s[k] for k in cls.__dataclass_fields__ if k in s and s[k] is not None}
        if "stop" in fields:
            fields["stop"] = tuple(fields["stop"])
        return cls(**fields)


def _kwargs(cfg: LlmSettings, messages: list[dict[str, str]]) -> dict[str, Any]:
    kw: dict[str, Any] = {
        "model": cfg.model,
        "messages": messages,
        "temperature": cfg.temperature,
        "top_p": cfg.top_p,
        "max_tokens": cfg.max_tokens,
        "stream": True,
        "drop_params": True,
        "timeout": 300 if "openclaw" in cfg.model.lower() else 90,
        "num_retries": 0,
    }
    if cfg.frequency_penalty:
        kw["frequency_penalty"] = cfg.frequency_penalty
    if cfg.presence_penalty:
        kw["presence_penalty"] = cfg.presence_penalty
    if cfg.stop:
        kw["stop"] = list(cfg.stop)
    if cfg.api_base:
        kw["api_base"] = cfg.api_base
    if cfg.api_key:
        kw["api_key"] = cfg.api_key
    elif cfg.model.startswith(("lm_studio/", "openai/", "ollama/", "hosted_vllm/")):
        kw["api_key"] = "not-needed"
    extra = {}
    if cfg.min_p:
        extra["min_p"] = cfg.min_p
    if cfg.top_k:
        extra["top_k"] = cfg.top_k
    if cfg.repetition_penalty and cfg.repetition_penalty != 1.0:
        extra["repetition_penalty"] = cfg.repetition_penalty
    if extra and cfg.model.startswith(("openai/", "lm_studio/", "hosted_vllm/")):
        kw["extra_body"] = extra
    elif cfg.model.startswith("ollama/"):
        kw.update(extra)
    return kw


def request_preview(cfg: LlmSettings, messages: list[dict[str, str]]) -> dict[str, Any]:
    """Exact input to LiteLLM, with transport credentials omitted."""
    return {key: value for key, value in _kwargs(cfg, messages).items() if key != "api_key"}


async def stream_chat(
    cfg: LlmSettings, messages: list[dict[str, str]], cancel: asyncio.Event | None = None
) -> AsyncIterator[str]:
    """Yield text deltas. Raises on provider errors (with a readable message)."""
    import litellm  # imported lazily: it is slow to import and big

    litellm.suppress_debug_info = True
    resp = None
    pending: asyncio.Future[Any] | None = None
    stopper = asyncio.create_task(cancel.wait()) if cancel is not None else None
    try:
        async def wait_or_stop(awaitable: Any) -> Any:
            nonlocal pending
            pending = asyncio.ensure_future(awaitable)
            if stopper is None:
                return await pending
            done, _ = await asyncio.wait({pending, stopper}, return_when=asyncio.FIRST_COMPLETED)
            if stopper in done:
                pending.cancel()
                await asyncio.gather(pending, return_exceptions=True)
                return None
            return await pending

        resp = await wait_or_stop(litellm.acompletion(**_kwargs(cfg, messages)))
        if resp is None:
            return
        iterator = resp.__aiter__()
        while True:
            try:
                chunk = await wait_or_stop(anext(iterator))
            except StopAsyncIteration:
                break
            if chunk is None:
                break
            try:
                delta = chunk.choices[0].delta.content
            except (AttributeError, IndexError):
                delta = None
            if delta:
                yield delta
    finally:
        for task in (pending, stopper):
            if task is not None:
                task.cancel()
        await asyncio.gather(*(task for task in (pending, stopper) if task is not None), return_exceptions=True)
        close = getattr(resp, "aclose", None)
        if close is not None:
            try:
                await close()
            except Exception:  # pragma: no cover - best effort
                pass


def friendly_error(exc: BaseException) -> str:
    text = str(exc)
    low = text.lower()
    if "timeout" in low or "timed out" in low:
        return "The model server timed out. Check that your model is loaded and responding."
    if "connection" in low and ("refused" in low or "connect" in low):
        return "Can't reach the model server. Is LM Studio / Ollama running with a model loaded?"
    if "429" in low or "rate limit" in low or "quota" in low:
        return "The model provider is rate-limiting this key (quota exhausted). Try again later or switch model."
    if "401" in low or "api key" in low or "unauthorized" in low:
        return "The model provider rejected the API key."
    if "404" in low or "not found" in low:
        return "Model not found. Check the model name in Settings."
    return "The model request failed. Check the model, endpoint and provider settings."


__all__ = ["LlmSettings", "stream_chat", "friendly_error"]
