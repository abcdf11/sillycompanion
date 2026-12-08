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
import re
from dataclasses import dataclass
from typing import Any, AsyncIterator

from .backends import stream_text_completion

logger = logging.getLogger("phoebe.sidecar.llm")

_EXTRA_BODY_SAMPLERS = ("min_p", "top_k", "repetition_penalty", "typical_p", "top_a")

# Thinking models (Gemma 4, Qwen3, DeepSeek-R1, gpt-oss...) spend completion tokens on hidden
# reasoning before the visible reply. Counting that against the user's reply length cuts
# replies off mid-sentence (or leaves them empty), so these routes get extra headroom.
REASONING_HEADROOM = 1024
_REASONING_MODEL_RE = re.compile(
    r"gemma-?4|qwen-?3|qwq|deepseek-?r1|gpt-oss|magistral|phi-?4-?(mini-)?reasoning|reasoning|thinking",
    re.IGNORECASE,
)
_learned_reasoners: set[tuple[str, str]] = set()


def _route_key(cfg: "LlmSettings") -> tuple[str, str]:
    return (cfg.model.strip().lower(), cfg.api_base.strip().rstrip("/").lower())


def is_reasoning_route(cfg: "LlmSettings") -> bool:
    """Known thinking-model family, or a route that has streamed reasoning before."""
    return bool(_REASONING_MODEL_RE.search(cfg.model or "")) or _route_key(cfg) in _learned_reasoners


def _note_reasoning(cfg: "LlmSettings") -> None:
    key = _route_key(cfg)
    if key not in _learned_reasoners:
        _learned_reasoners.add(key)
        logger.info("Model %s streams hidden reasoning; adding %d tokens of headroom from now on.",
                    cfg.model, REASONING_HEADROOM)


def effective_max_tokens(cfg: "LlmSettings") -> int:
    """Completion budget sent to the provider: the reply length plus reasoning headroom."""
    base = int(cfg.max_tokens or 400)
    return base + REASONING_HEADROOM if is_reasoning_route(cfg) else base


@dataclass
class LlmSettings:
    model: str = "lm_studio/google/gemma-4-e4b"
    api_base: str = "http://127.0.0.1:1234/v1"
    api_key: str = ""
    api_mode: str = "chat"  # "chat" | "text"
    backend: str = "litellm"  # "litellm" | "koboldcpp" | "llamacpp" | "ooba_text" | "novelai" | "horde"
    instruct_template: str = "chatml"
    novelai_api_key: str = ""
    horde_api_key: str = ""
    temperature: float = 0.9
    top_p: float = 1.0
    max_tokens: int = 400
    frequency_penalty: float = 0.0
    presence_penalty: float = 0.0
    min_p: float = 0.0
    top_k: int = 0
    repetition_penalty: float = 1.0
    typical_p: float = 1.0
    top_a: float = 0.0
    tfs: float = 1.0
    smoothing_factor: float = 0.0
    mirostat_mode: int = 0
    mirostat_tau: float = 5.0
    mirostat_eta: float = 0.1
    dry_multiplier: float = 0.0
    dry_base: float = 1.75
    dry_allowed_length: int = 2
    xtc_threshold: float = 0.1
    xtc_probability: float = 0.0
    banned_tokens: str = ""
    stop_strings: str = ""
    openclaw_timeout_sec: int = 900
    stop: tuple[str, ...] = ()

    @classmethod
    def from_settings(cls, s: dict[str, Any]) -> "LlmSettings":
        fields = {k: s[k] for k in cls.__dataclass_fields__ if k in s and s[k] is not None}
        if "stop" in fields:
            fields["stop"] = tuple(fields["stop"])
        return cls(**fields)


def _uses_direct_text(cfg: LlmSettings) -> bool:
    return cfg.api_mode == "text" or cfg.backend != "litellm"


def supports_tools(cfg: LlmSettings) -> bool:
    """Whether LiteLLM will actually forward ``tools`` for this route.

    LiteLLM silently drops unsupported params (``drop_params``), e.g. ``tools`` on the
    plain ``ollama/`` route (``ollama_chat/`` supports them), so check before relying on it.
    """
    if _uses_direct_text(cfg):
        return False
    provider, _, model = cfg.model.partition("/")
    if not model:
        return False
    try:
        import litellm

        params = litellm.get_supported_openai_params(model=model, custom_llm_provider=provider) or []
    except Exception:
        return False
    return "tools" in params


def _kwargs(cfg: LlmSettings, messages: list[dict[str, Any]], tools: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    kw: dict[str, Any] = {
        "model": cfg.model,
        "messages": messages,
        "temperature": cfg.temperature,
        "top_p": cfg.top_p,
        "max_tokens": effective_max_tokens(cfg),
        "stream": True,
        "drop_params": True,
        "timeout": max(60, min(3600, int(cfg.openclaw_timeout_sec or 900))) if "openclaw" in cfg.model.lower() else 90,
        "num_retries": 0,
    }
    if tools:
        kw["tools"] = tools
        kw["tool_choice"] = "auto"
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


def request_preview(
    cfg: LlmSettings, messages: list[dict[str, Any]], tools: list[dict[str, Any]] | None = None
) -> dict[str, Any]:
    """Exact input to LiteLLM or direct text backend, with transport credentials omitted."""
    if _uses_direct_text(cfg):
        return {
            "backend": cfg.backend,
            "api_mode": cfg.api_mode,
            "instruct_template": cfg.instruct_template,
            "model": cfg.model,
            "api_base": cfg.api_base,
            "temperature": cfg.temperature,
            "top_p": cfg.top_p,
            "min_p": cfg.min_p,
            "max_tokens": cfg.max_tokens,
            "dry_multiplier": cfg.dry_multiplier,
            "xtc_probability": cfg.xtc_probability,
            "messages": messages,
        }
    return {key: value for key, value in _kwargs(cfg, messages, tools).items() if key != "api_key"}


async def stream_chat(
    cfg: LlmSettings, messages: list[dict[str, str]], cancel: asyncio.Event | None = None
) -> AsyncIterator[str]:
    """Yield text deltas. Raises on provider errors (with a readable message)."""
    if _uses_direct_text(cfg):
        async for delta in stream_text_completion(cfg, messages, cancel):
            if delta:
                yield delta
        return
    async for chunk in _stream_chunks(cfg, messages, cancel):
        try:
            delta = chunk.choices[0].delta.content
        except (AttributeError, IndexError):
            delta = None
        if delta:
            yield delta


async def stream_chat_events(
    cfg: LlmSettings,
    messages: list[dict[str, Any]],
    cancel: asyncio.Event | None = None,
    tools: list[dict[str, Any]] | None = None,
) -> AsyncIterator[dict[str, Any]]:
    """Stream one model turn as events.

    Yields ``{"type": "text", "delta": str}`` while streaming, then at most one
    ``{"type": "tool_calls", "calls": [{"id", "name", "arguments"}]}`` (arguments is the
    raw JSON string the model produced) and finally ``{"type": "usage", ...}`` when the
    provider reports measured token usage.
    """
    if _uses_direct_text(cfg):
        async for delta in stream_text_completion(cfg, messages, cancel):
            if delta:
                yield {"type": "text", "delta": delta}
        return
    calls: dict[int, dict[str, str]] = {}
    usage: dict[str, Any] | None = None
    async for chunk in _stream_chunks(cfg, messages, cancel, tools):
        u = getattr(chunk, "usage", None)
        if u:
            usage = {
                "prompt_tokens": getattr(u, "prompt_tokens", None),
                "completion_tokens": getattr(u, "completion_tokens", None),
                "total_tokens": getattr(u, "total_tokens", None),
            }
        try:
            delta = chunk.choices[0].delta
        except (AttributeError, IndexError):
            continue
        text = getattr(delta, "content", None)
        if text:
            yield {"type": "text", "delta": text}
        for tc in getattr(delta, "tool_calls", None) or []:
            index = getattr(tc, "index", None)
            if index is None:
                index = len(calls)
            slot = calls.setdefault(int(index), {"id": "", "name": "", "arguments": ""})
            if getattr(tc, "id", None):
                slot["id"] = str(tc.id)
            fn = getattr(tc, "function", None)
            if fn is not None:
                name = getattr(fn, "name", None)
                if name:
                    # most providers send the whole name once; some repeat it on every
                    # chunk; a few split it. Repeats of the full name are ignored.
                    if not slot["name"]:
                        slot["name"] = str(name)
                    elif str(name) != slot["name"]:
                        slot["name"] += str(name)
                if getattr(fn, "arguments", None):
                    slot["arguments"] += str(fn.arguments)
    if calls:
        ordered = [calls[i] for i in sorted(calls)]
        for i, call in enumerate(ordered):
            call["id"] = call["id"] or f"call_{i}"
        yield {"type": "tool_calls", "calls": [c for c in ordered if c["name"]]}
    if usage:
        yield {"type": "usage", **usage}


async def _stream_chunks(
    cfg: LlmSettings,
    messages: list[dict[str, Any]],
    cancel: asyncio.Event | None = None,
    tools: list[dict[str, Any]] | None = None,
) -> AsyncIterator[Any]:
    """Raw LiteLLM stream chunks, cancellable even before the provider answers."""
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

        resp = await wait_or_stop(litellm.acompletion(**_kwargs(cfg, messages, tools)))
        if resp is None:
            return
        iterator = resp.__aiter__()
        saw_reasoning = False
        while True:
            try:
                chunk = await wait_or_stop(anext(iterator))
            except StopAsyncIteration:
                break
            if chunk is None:
                break
            if not saw_reasoning and _chunk_has_reasoning(chunk):
                saw_reasoning = True
                _note_reasoning(cfg)
            yield chunk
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


def _chunk_has_reasoning(chunk: Any) -> bool:
    try:
        delta = chunk.choices[0].delta
    except (AttributeError, IndexError):
        return False
    return bool(getattr(delta, "reasoning_content", None) or getattr(delta, "reasoning", None))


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


__all__ = [
    "LlmSettings",
    "stream_chat",
    "stream_chat_events",
    "supports_tools",
    "friendly_error",
    "effective_max_tokens",
    "is_reasoning_route",
    "REASONING_HEADROOM",
]
