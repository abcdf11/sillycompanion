"""Direct Text Completion backends (KoboldCpp, llama.cpp, Oobabooga/TabbyAPI, NovelAI, AI Horde)
and model list discovery endpoints."""

from __future__ import annotations

import asyncio
import json
import urllib.error
import urllib.request
from typing import Any, AsyncIterator

from .instruct import format_instruct_prompt


def _headers(api_key: str = "") -> dict[str, str]:
    h = {"Content-Type": "application/json"}
    if api_key.strip():
        h["Authorization"] = f"Bearer {api_key.strip()}"
    return h


def _opener(url: str) -> urllib.request.OpenerDirector:
    if "127.0.0.1" in url or "localhost" in url:
        return urllib.request.build_opener(urllib.request.ProxyHandler({}))
    return urllib.request.build_opener()


def list_backend_models_sync(backend: str, api_base: str, api_key: str = "") -> list[str]:
    """Query local or remote backend for available model IDs."""
    base = (api_base or "").strip().rstrip("/")
    b = (backend or "litellm").lower()
    if b == "novelai":
        return ["llama-3-erato-v1", "kayra-v1", "clio-v1"]
    if b == "horde":
        req = urllib.request.Request("https://stablehorde.net/api/v2/status/models?type=text", headers={"Client-Agent": "SillyCompanion:0.3:local"})
        with _opener("https://stablehorde.net").open(req, timeout=8) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        return [str(m.get("name")) for m in data if isinstance(m, dict) and m.get("name")][:40]

    if b == "koboldcpp" and base:
        req = urllib.request.Request(f"{base}/api/v1/model", headers=_headers(api_key))
        with _opener(base).open(req, timeout=5) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        name = str(data.get("result") or "").strip()
        return [name] if name else []

    if base.endswith("/11434") or ":11434" in base:
        root = base.removesuffix("/v1")
        req = urllib.request.Request(f"{root}/api/tags")
        with _opener(root).open(req, timeout=5) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        return [f"ollama_chat/{m['name']}" for m in (data.get("models") or []) if m.get("name")]

    if not base:
        return []
    models_url = f"{base}/models" if base.endswith("/v1") else f"{base}/v1/models"
    req = urllib.request.Request(models_url, headers=_headers(api_key))
    with _opener(models_url).open(req, timeout=5) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    items = data.get("data") or []
    return [str(m["id"]) for m in items if isinstance(m, dict) and m.get("id")][:60]


async def list_backend_models(backend: str, api_base: str, api_key: str = "") -> list[str]:
    return await asyncio.to_thread(list_backend_models_sync, backend, api_base, api_key)


def _iter_sse_sync(
    url: str,
    body: dict[str, Any],
    headers: dict[str, str],
    out_q: asyncio.Queue[str | Exception | None],
    loop: asyncio.AbstractEventLoop,
    backend: str,
    cancel: asyncio.Event | None,
) -> None:
    try:
        req = urllib.request.Request(url, data=json.dumps(body).encode("utf-8"), headers=headers, method="POST")
        with _opener(url).open(req, timeout=120) as resp:
            ctype = (resp.headers.get("Content-Type") or "").lower()
            if "text/event-stream" not in ctype and backend in ("koboldcpp", "novelai", "ooba_text"):
                raw = json.loads(resp.read().decode("utf-8"))
                txt = (
                    (raw.get("results") or [{}])[0].get("text")
                    or (raw.get("choices") or [{}])[0].get("text")
                    or raw.get("output")
                    or raw.get("content")
                    or ""
                )
                if txt:
                    loop.call_soon_threadsafe(out_q.put_nowait, str(txt))
                return

            for raw_line in resp:
                if cancel is not None and cancel.is_set():
                    break
                line = raw_line.decode("utf-8", errors="ignore").strip()
                if not line or not line.startswith("data:"):
                    continue
                payload_str = line[5:].strip()
                if payload_str == "[DONE]":
                    break
                try:
                    data = json.loads(payload_str)
                except ValueError:
                    continue
                delta = ""
                if backend == "koboldcpp":
                    delta = str(data.get("token") or "")
                elif backend == "llamacpp":
                    delta = str(data.get("content") or "")
                elif backend == "novelai":
                    delta = str(data.get("token") or "")
                else:
                    choice = (data.get("choices") or [{}])[0]
                    delta = str(choice.get("text") or (choice.get("delta") or {}).get("content") or "")
                if delta:
                    loop.call_soon_threadsafe(out_q.put_nowait, delta)
    except Exception as exc:
        loop.call_soon_threadsafe(out_q.put_nowait, exc)
    finally:
        loop.call_soon_threadsafe(out_q.put_nowait, None)


async def _stream_horde(
    prompt: str,
    cfg: Any,
    stops: list[str],
    cancel: asyncio.Event | None,
) -> AsyncIterator[str]:
    base = (getattr(cfg, "api_base", "") or "https://stablehorde.net").strip().rstrip("/")
    api_key = (getattr(cfg, "horde_api_key", "") or getattr(cfg, "api_key", "") or "0000000000").strip()
    model = (getattr(cfg, "model", "") or "aphrodite/koboldai/LLaMA2-13B-Tiefighter").removeprefix("horde/")

    def _submit() -> str:
        body = {
            "prompt": prompt,
            "models": [model] if model else [],
            "params": {
                "temperature": float(cfg.temperature),
                "top_p": float(cfg.top_p),
                "top_k": int(cfg.top_k),
                "rep_pen": float(cfg.repetition_penalty),
                "max_length": int(cfg.max_tokens),
                "stop_sequence": stops,
            },
        }
        req = urllib.request.Request(
            f"{base}/api/v2/generate/text/async",
            data=json.dumps(body).encode("utf-8"),
            headers={"Content-Type": "application/json", "apikey": api_key, "Client-Agent": "SillyCompanion:0.3:local"},
            method="POST",
        )
        with _opener(base).open(req, timeout=20) as resp:
            return str(json.loads(resp.read().decode("utf-8"))["id"])

    job_id = await asyncio.to_thread(_submit)
    for _ in range(90):
        if cancel is not None and cancel.is_set():
            return
        await asyncio.sleep(1.5)

        def _poll() -> dict[str, Any]:
            req = urllib.request.Request(
                f"{base}/api/v2/generate/text/status/{job_id}",
                headers={"Client-Agent": "SillyCompanion:0.3:local"},
            )
            with _opener(base).open(req, timeout=15) as resp:
                return json.loads(resp.read().decode("utf-8"))

        st = await asyncio.to_thread(_poll)
        if st.get("done"):
            gens = st.get("generations") or []
            if gens and gens[0].get("text"):
                yield str(gens[0]["text"])
            return
    raise TimeoutError("AI Horde generation timed out.")


async def stream_text_completion(
    cfg: Any,
    messages: list[dict[str, Any]],
    cancel: asyncio.Event | None = None,
) -> AsyncIterator[str]:
    """Stream completions directly from KoboldCpp, llama.cpp, Oobabooga/TabbyAPI, NovelAI, or AI Horde."""
    backend = (getattr(cfg, "backend", "litellm") or "ooba_text").lower()
    if backend == "litellm":
        backend = "ooba_text"

    prompt, default_stops = format_instruct_prompt(
        messages,
        getattr(cfg, "instruct_template", "chatml"),
    )
    user_stops = [s.strip() for s in str(getattr(cfg, "stop_strings", "") or "").splitlines() if s.strip()]
    stops = list(dict.fromkeys([*user_stops, *list(getattr(cfg, "stop", ()) or ()), *default_stops]))

    if backend == "horde":
        async for chunk in _stream_horde(prompt, cfg, stops, cancel):
            yield chunk
        return

    base = (getattr(cfg, "api_base", "") or "").strip().rstrip("/")
    api_key = (getattr(cfg, "api_key", "") or "").strip()

    if backend == "koboldcpp":
        url = f"{base or 'http://127.0.0.1:5001'}/api/extra/generate/stream"
        body: dict[str, Any] = {
            "prompt": prompt,
            "max_length": int(cfg.max_tokens),
            "temperature": float(cfg.temperature),
            "top_p": float(cfg.top_p),
            "min_p": float(cfg.min_p),
            "top_k": int(cfg.top_k),
            "rep_pen": float(cfg.repetition_penalty),
            "typical": float(getattr(cfg, "typical_p", 1.0)),
            "tfs": float(getattr(cfg, "tfs", 1.0)),
            "top_a": float(getattr(cfg, "top_a", 0.0)),
            "smoothing_factor": float(getattr(cfg, "smoothing_factor", 0.0)),
            "mirostat": int(getattr(cfg, "mirostat_mode", 0)),
            "mirostat_tau": float(getattr(cfg, "mirostat_tau", 5.0)),
            "mirostat_eta": float(getattr(cfg, "mirostat_eta", 0.1)),
            "dry_multiplier": float(getattr(cfg, "dry_multiplier", 0.0)),
            "dry_base": float(getattr(cfg, "dry_base", 1.75)),
            "dry_allowed_length": int(getattr(cfg, "dry_allowed_length", 2)),
            "xtc_threshold": float(getattr(cfg, "xtc_threshold", 0.1)),
            "xtc_probability": float(getattr(cfg, "xtc_probability", 0.0)),
            "stop_sequence": stops,
        }
        headers = _headers(api_key)
    elif backend == "llamacpp":
        url = f"{base or 'http://127.0.0.1:8080'}/completion"
        body = {
            "prompt": prompt,
            "stream": True,
            "n_predict": int(cfg.max_tokens),
            "temperature": float(cfg.temperature),
            "top_p": float(cfg.top_p),
            "min_p": float(cfg.min_p),
            "top_k": int(cfg.top_k),
            "repeat_penalty": float(cfg.repetition_penalty),
            "typical_p": float(getattr(cfg, "typical_p", 1.0)),
            "tfs_z": float(getattr(cfg, "tfs", 1.0)),
            "mirostat": int(getattr(cfg, "mirostat_mode", 0)),
            "mirostat_tau": float(getattr(cfg, "mirostat_tau", 5.0)),
            "mirostat_eta": float(getattr(cfg, "mirostat_eta", 0.1)),
            "dry_multiplier": float(getattr(cfg, "dry_multiplier", 0.0)),
            "dry_base": float(getattr(cfg, "dry_base", 1.75)),
            "dry_allowed_length": int(getattr(cfg, "dry_allowed_length", 2)),
            "xtc_threshold": float(getattr(cfg, "xtc_threshold", 0.1)),
            "xtc_probability": float(getattr(cfg, "xtc_probability", 0.0)),
            "stop": stops,
        }
        headers = _headers(api_key)
    elif backend == "novelai":
        nai_key = (getattr(cfg, "novelai_api_key", "") or api_key).strip()
        if not nai_key:
            raise ValueError("Set your NovelAI API key in settings first.")
        url = f"{base or 'https://text.novelai.net'}/ai/generate-stream"
        model = str(cfg.model or "llama-3-erato-v1").removeprefix("novelai/")
        body = {
            "input": prompt,
            "model": model,
            "parameters": {
                "temperature": float(cfg.temperature),
                "top_p": float(cfg.top_p),
                "min_p": float(cfg.min_p),
                "top_k": int(cfg.top_k),
                "repetition_penalty": float(cfg.repetition_penalty),
                "max_length": min(2048, int(cfg.max_tokens)),
                "use_string": True,
                "stop_sequences": [[ord(c) for c in s[:8]] for s in stops[:4]],
            },
        }
        headers = _headers(nai_key)
    else:
        # Oobabooga / TabbyAPI / vLLM OpenAI-compatible /v1/completions
        clean_base = base or "http://127.0.0.1:5000"
        url = f"{clean_base}/completions" if clean_base.endswith("/v1") else f"{clean_base}/v1/completions"
        body = {
            "prompt": prompt,
            "stream": True,
            "max_tokens": int(cfg.max_tokens),
            "temperature": float(cfg.temperature),
            "top_p": float(cfg.top_p),
            "min_p": float(cfg.min_p),
            "top_k": int(cfg.top_k),
            "repetition_penalty": float(cfg.repetition_penalty),
            "frequency_penalty": float(cfg.frequency_penalty),
            "presence_penalty": float(cfg.presence_penalty),
            "dry_multiplier": float(getattr(cfg, "dry_multiplier", 0.0)),
            "xtc_probability": float(getattr(cfg, "xtc_probability", 0.0)),
            "stop": stops,
        }
        if cfg.model and "/" in cfg.model:
            body["model"] = cfg.model.split("/", 1)[1]
        elif cfg.model:
            body["model"] = cfg.model
        headers = _headers(api_key)

    loop = asyncio.get_running_loop()
    out_q: asyncio.Queue[str | Exception | None] = asyncio.Queue()
    worker = loop.run_in_executor(None, _iter_sse_sync, url, body, headers, out_q, loop, backend, cancel)
    try:
        while True:
            item = await out_q.get()
            if item is None:
                break
            if isinstance(item, Exception):
                raise item
            yield item
    finally:
        await asyncio.gather(worker, return_exceptions=True)


__all__ = ["list_backend_models", "stream_text_completion"]
