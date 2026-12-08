"""Built-in Workbench Extensions: Image Generation (Pollinations/A1111/ComfyUI/sd.cpp/OpenAI) and Translation."""

from __future__ import annotations

import asyncio
import base64
import json
import random
import shlex
import shutil
import subprocess
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from pathlib import Path
from typing import Any


def _opener(url: str) -> urllib.request.OpenerDirector:
    if "127.0.0.1" in url or "localhost" in url:
        return urllib.request.build_opener(urllib.request.ProxyHandler({}))
    return urllib.request.build_opener()


def _redact(text: str, *secrets: str) -> str:
    out = text
    for s in secrets:
        if s:
            out = out.replace(s, "[redacted]")
    return out


def _detect_output_image(raw: bytes) -> tuple[str, str]:
    if raw.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png", ".png"
    if raw.startswith(b"\xff\xd8\xff"):
        return "image/jpeg", ".jpg"
    if len(raw) >= 12 and raw[:4] == b"RIFF" and raw[8:12] == b"WEBP":
        return "image/webp", ".webp"
    return "image/png", ".png"


def _join_prompt(prompt: str, prefix: str, suffix: str) -> str:
    parts = [p.strip() for p in (prefix, prompt, suffix) if p and p.strip()]
    return ", ".join(parts)


def render_comfy_workflow(
    workflow_json: str,
    *,
    prompt: str,
    negative_prompt: str,
    seed: int,
    steps: int,
    cfg: float,
    width: int,
    height: int,
    model: str,
) -> dict[str, Any]:
    """Parse a ComfyUI API workflow JSON and substitute placeholders safely."""
    parsed = json.loads(workflow_json)
    if not isinstance(parsed, dict):
        raise ValueError("ComfyUI workflow JSON must be a JSON object.")

    exact_map: dict[str, int | float | str] = {
        "%seed%": int(seed),
        "%steps%": int(steps),
        "%cfg%": float(cfg),
        "%width%": int(width),
        "%height%": int(height),
    }
    text_map: dict[str, str] = {
        "%prompt%": prompt,
        "{{prompt}}": prompt,
        "%negative_prompt%": negative_prompt,
        "{{negative_prompt}}": negative_prompt,
        "%model%": model,
        "{{model}}": model,
        "%seed%": str(seed),
        "%steps%": str(steps),
        "%cfg%": str(cfg),
        "%width%": str(width),
        "%height%": str(height),
    }

    def _walk(node: Any) -> Any:
        if isinstance(node, dict):
            return {k: _walk(v) for k, v in node.items()}
        if isinstance(node, list):
            return [_walk(v) for v in node]
        if isinstance(node, str):
            if node in exact_map:
                return exact_map[node]
            out = node
            for token, replacement in text_map.items():
                if token in out:
                    out = out.replace(token, replacement)
            return out
        return node

    rendered = _walk(parsed)
    return rendered if "prompt" in rendered else {"prompt": rendered}


def _call_pollinations(
    clean_prompt: str,
    *,
    model: str,
    width: int,
    height: int,
    seed: int,
    negative_prompt: str,
) -> bytes:
    params: dict[str, Any] = {
        "nologo": "true",
        "width": width,
        "height": height,
    }
    if model and model.lower() in {"flux", "turbo", "flux-realism", "flux-anime", "flux-3d", "any-dark", "gptimage"}:
        params["model"] = model
    if seed >= 0:
        params["seed"] = seed
    if negative_prompt:
        params["negative"] = negative_prompt[:500]
    endpoint = f"https://image.pollinations.ai/prompt/{urllib.parse.quote(clean_prompt)}?{urllib.parse.urlencode(params)}"
    req = urllib.request.Request(endpoint, headers={"User-Agent": "SillyCompanion/0.3"})
    with urllib.request.urlopen(req, timeout=60) as resp:
        raw = resp.read()
    if len(raw) < 64:
        raise RuntimeError("Pollinations returned an empty image.")
    return raw


def _call_a1111(
    full_prompt: str,
    *,
    url: str,
    model: str,
    negative_prompt: str,
    width: int,
    height: int,
    steps: int,
    cfg: float,
    sampler: str,
    seed: int,
) -> bytes:
    endpoint = f"{url or 'http://127.0.0.1:7860'}/sdapi/v1/txt2img"
    payload: dict[str, Any] = {
        "prompt": full_prompt,
        "negative_prompt": negative_prompt,
        "steps": steps,
        "cfg_scale": cfg,
        "width": width,
        "height": height,
        "seed": seed,
    }
    if sampler:
        payload["sampler_name"] = sampler
    if model:
        payload["override_settings"] = {"sd_model_checkpoint": model}
    body = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(endpoint, data=body, headers={"Content-Type": "application/json"}, method="POST")
    with _opener(endpoint).open(req, timeout=180) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    images = data.get("images") or []
    if not images:
        raise RuntimeError("Automatic1111 returned no images.")
    return base64.b64decode(str(images[0]).split(",", 1)[-1])


def _call_comfyui(
    full_prompt: str,
    *,
    url: str,
    model: str,
    negative_prompt: str,
    width: int,
    height: int,
    steps: int,
    cfg: float,
    sampler: str,
    seed: int,
    workflow_json: str,
) -> bytes:
    base = url or "http://127.0.0.1:8188"
    actual_seed = seed if seed >= 0 else random.randint(1, 2**31 - 1)
    if workflow_json.strip():
        wf = render_comfy_workflow(
            workflow_json,
            prompt=full_prompt,
            negative_prompt=negative_prompt,
            seed=actual_seed,
            steps=steps,
            cfg=cfg,
            width=width,
            height=height,
            model=model or "v1-5-pruned-emaonly.safetensors",
        )
    else:
        wf = {
            "prompt": {
                "3": {
                    "class_type": "KSampler",
                    "inputs": {
                        "seed": actual_seed,
                        "steps": steps,
                        "cfg": cfg,
                        "sampler_name": sampler or "euler",
                        "scheduler": "normal",
                        "denoise": 1,
                        "model": ["4", 0],
                        "positive": ["6", 0],
                        "negative": ["7", 0],
                        "latent_image": ["5", 0],
                    },
                },
                "4": {
                    "class_type": "CheckpointLoaderSimple",
                    "inputs": {"ckpt_name": model or "v1-5-pruned-emaonly.safetensors"},
                },
                "5": {
                    "class_type": "EmptyLatentImage",
                    "inputs": {"width": width, "height": height, "batch_size": 1},
                },
                "6": {"class_type": "CLIPTextEncode", "inputs": {"text": full_prompt, "clip": ["4", 1]}},
                "7": {
                    "class_type": "CLIPTextEncode",
                    "inputs": {"text": negative_prompt or "blurry, low quality", "clip": ["4", 1]},
                },
                "8": {"class_type": "VAEDecode", "inputs": {"samples": ["3", 0], "vae": ["4", 2]}},
                "9": {
                    "class_type": "SaveImage",
                    "inputs": {"filename_prefix": "SillyCompanion", "images": ["8", 0]},
                },
            }
        }
    req = urllib.request.Request(
        f"{base}/prompt",
        data=json.dumps(wf).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with _opener(base).open(req, timeout=30) as resp:
        queued = json.loads(resp.read().decode("utf-8"))
    pid = queued.get("prompt_id")
    if not pid:
        raise RuntimeError("ComfyUI did not return a prompt_id.")
    for _ in range(120):
        time.sleep(1.0)
        hist_req = urllib.request.Request(f"{base}/history/{pid}")
        with _opener(base).open(hist_req, timeout=15) as hresp:
            hist = json.loads(hresp.read().decode("utf-8"))
        if pid in hist:
            outputs = (hist[pid].get("outputs") or {}).values()
            for node_out in outputs:
                imgs = node_out.get("images") or []
                if imgs:
                    info = imgs[0]
                    q = urllib.parse.urlencode(
                        {
                            "filename": info["filename"],
                            "subfolder": info.get("subfolder", ""),
                            "type": info.get("type", "output"),
                        }
                    )
                    with _opener(base).open(f"{base}/view?{q}", timeout=30) as img_resp:
                        return img_resp.read()
            raise RuntimeError("ComfyUI finished without producing an image.")
    raise RuntimeError("ComfyUI image generation timed out.")


def _call_sd_cpp(
    full_prompt: str,
    *,
    url: str,
    model: str,
    negative_prompt: str,
    width: int,
    height: int,
    steps: int,
    cfg: float,
    seed: int,
    extra_args: str,
    out_dir: Path,
) -> bytes:
    target_spec = url.strip()
    if target_spec.startswith(("http://", "https://")):
        base = target_spec.rstrip("/")
        payload: dict[str, Any] = {
            "prompt": full_prompt,
            "size": f"{width}x{height}",
            "response_format": "b64_json",
        }
        if model:
            payload["model"] = model
        try:
            req = urllib.request.Request(
                f"{base}/v1/images/generations",
                data=json.dumps(payload).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with _opener(base).open(req, timeout=180) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            first = (data.get("data") or [{}])[0]
            if first.get("b64_json"):
                return base64.b64decode(first["b64_json"])
        except urllib.error.HTTPError as exc:
            if exc.code != 404:
                raise
            return _call_a1111(
                full_prompt,
                url=base,
                model=model,
                negative_prompt=negative_prompt,
                width=width,
                height=height,
                steps=steps,
                cfg=cfg,
                sampler="",
                seed=seed,
            )

    binary = target_spec or shutil.which("sd-cli") or shutil.which("sd") or ""
    if not binary:
        raise RuntimeError("Set the path to sd-cli / sd.exe (or an http:// URL) in Endpoint / Binary Path.")
    bin_path = Path(binary)
    if not bin_path.is_file():
        resolved = shutil.which(binary)
        if not resolved:
            raise RuntimeError(f"stable-diffusion.cpp binary not found: {binary}")
        bin_path = Path(resolved)
    if not model:
        raise RuntimeError("Set Model / Checkpoint to a local .gguf or .safetensors path for sd_cpp.")

    tmp_out = out_dir / f"_sdcpp_{uuid.uuid4().hex[:8]}.png"
    argv = [
        str(bin_path),
        "-m",
        model,
        "-p",
        full_prompt,
        "-W",
        str(width),
        "-H",
        str(height),
        "--steps",
        str(steps),
        "--cfg-scale",
        str(cfg),
        "-o",
        str(tmp_out),
    ]
    if negative_prompt:
        argv.extend(["-n", negative_prompt])
    if seed >= 0:
        argv.extend(["-s", str(seed)])
    if extra_args.strip():
        argv.extend([a.strip('"') for a in shlex.split(extra_args.strip(), posix=False) if a.strip('"')])

    try:
        proc = subprocess.run(argv, shell=False, capture_output=True, text=True, timeout=240, check=False)
        if proc.returncode != 0:
            err = (proc.stderr or proc.stdout or "").strip()[:300]
            raise RuntimeError(f"sd_cpp exited with {proc.returncode}: {err}")
        if not tmp_out.is_file():
            raise RuntimeError("sd_cpp finished without writing the output PNG.")
        return tmp_out.read_bytes()
    finally:
        tmp_out.unlink(missing_ok=True)


def _call_openai_images(
    full_prompt: str,
    *,
    url: str,
    api_key: str,
    model: str,
    width: int,
    height: int,
) -> bytes:
    base = (url or "https://api.openai.com/v1").rstrip("/")
    is_local = "127.0.0.1" in base or "localhost" in base
    key = api_key
    if not key and not is_local:
        raise ValueError("Set Image API key in Workbench settings for OpenAI image generation.")
    endpoint = f"{base}/images/generations"
    payload: dict[str, Any] = {
        "model": model or "gpt-image-1",
        "prompt": full_prompt,
        "size": f"{width}x{height}" if base != "https://api.openai.com/v1" else "1024x1024",
        "response_format": "b64_json",
    }
    headers = {"Content-Type": "application/json"}
    if key:
        headers["Authorization"] = f"Bearer {key}"
    req = urllib.request.Request(endpoint, data=json.dumps(payload).encode("utf-8"), headers=headers, method="POST")
    try:
        with _opener(endpoint).open(req, timeout=90) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except Exception as exc:
        raise RuntimeError(_redact(str(exc), key)) from exc
    first = (data.get("data") or [{}])[0]
    if first.get("b64_json"):
        return base64.b64decode(first["b64_json"])
    if first.get("url"):
        with _opener(first["url"]).open(first["url"], timeout=60) as img_resp:
            return img_resp.read()
    raise RuntimeError("OpenAI image response missing data.")


async def generate_image(prompt: str, settings: dict[str, Any], out_dir: Path) -> dict[str, Any]:
    """Generate an image from ``prompt`` and save it safely inside ``out_dir``."""
    clean = (prompt or "").strip()[:2000]
    if not clean:
        raise ValueError("Provide an image prompt.")
    out_dir.mkdir(parents=True, exist_ok=True)

    provider = str(settings.get("image_provider") or "pollinations").strip().lower()
    url = str(settings.get("image_url") or "").strip().rstrip("/")
    api_key = str(settings.get("image_api_key") or "").strip() or (
        str(settings.get("api_key") or "").strip() if provider == "openai" else ""
    )
    model = str(settings.get("image_model") or "").strip()
    negative_prompt = str(settings.get("image_negative_prompt") or "").strip()[:1500]
    prefix = str(settings.get("image_prompt_prefix") or "").strip()
    suffix = str(settings.get("image_prompt_suffix") or "").strip()
    width = max(256, min(2048, int(settings.get("image_width") or 768)))
    height = max(256, min(2048, int(settings.get("image_height") or 768)))
    steps = max(1, min(100, int(settings.get("image_steps") or 24)))
    cfg = max(0.0, min(30.0, float(settings.get("image_cfg") if settings.get("image_cfg") is not None else 7.0)))
    sampler = str(settings.get("image_sampler") or "").strip()
    seed = int(settings.get("image_seed") if settings.get("image_seed") is not None else -1)
    workflow_json = str(settings.get("image_comfy_workflow_json") or "")
    sd_cpp_args = str(settings.get("image_sd_cpp_args") or "")
    fallback_free = bool(settings.get("image_fallback_free", True))
    full_prompt = _join_prompt(clean, prefix, suffix)

    def _run_provider(active: str) -> bytes:
        if active == "a1111":
            return _call_a1111(
                full_prompt,
                url=url,
                model=model,
                negative_prompt=negative_prompt,
                width=width,
                height=height,
                steps=steps,
                cfg=cfg,
                sampler=sampler,
                seed=seed,
            )
        if active == "comfyui":
            return _call_comfyui(
                full_prompt,
                url=url,
                model=model,
                negative_prompt=negative_prompt,
                width=width,
                height=height,
                steps=steps,
                cfg=cfg,
                sampler=sampler,
                seed=seed,
                workflow_json=workflow_json,
            )
        if active == "sd_cpp":
            return _call_sd_cpp(
                full_prompt,
                url=url,
                model=model,
                negative_prompt=negative_prompt,
                width=width,
                height=height,
                steps=steps,
                cfg=cfg,
                seed=seed,
                extra_args=sd_cpp_args,
                out_dir=out_dir,
            )
        if active == "openai":
            return _call_openai_images(
                full_prompt,
                url=url,
                api_key=api_key,
                model=model,
                width=width,
                height=height,
            )
        return _call_pollinations(
            full_prompt,
            model=model,
            width=width,
            height=height,
            seed=seed,
            negative_prompt=negative_prompt,
        )

    def _execute() -> tuple[bytes, str, bool, str]:
        try:
            return _run_provider(provider), provider, False, ""
        except Exception as exc:
            if provider != "pollinations" and fallback_free:
                reason = _redact(str(exc), api_key)[:260]
                raw_fallback = _run_provider("pollinations")
                return raw_fallback, "pollinations", True, reason
            raise

    raw, used_provider, fallback_used, fallback_reason = await asyncio.to_thread(_execute)
    mime, ext = _detect_output_image(raw)
    filename = f"img_{uuid.uuid4().hex[:12]}{ext}"
    target = out_dir / filename
    target.write_bytes(raw)
    return {
        "filename": filename,
        "mime": mime,
        "prompt": clean,
        "provider": used_provider,
        "requested_provider": provider,
        "fallback_used": fallback_used,
        "fallback_reason": fallback_reason,
        "bytes": len(raw),
    }


async def discover_image_models(settings: dict[str, Any]) -> dict[str, Any]:
    """Query local or remote image backend for installed models, samplers, and LoRAs."""
    provider = str(settings.get("image_provider") or "pollinations").strip().lower()
    url = str(settings.get("image_url") or "").strip().rstrip("/")
    model = str(settings.get("image_model") or "").strip()
    api_key = str(settings.get("image_api_key") or "").strip()

    def _discover() -> dict[str, Any]:
        models: list[str] = []
        samplers: list[str] = []
        loras: list[str] = []
        error: str | None = None
        try:
            if provider == "a1111":
                base = url or "http://127.0.0.1:7860"
                with _opener(base).open(f"{base}/sdapi/v1/sd-models", timeout=10) as resp:
                    items = json.loads(resp.read().decode("utf-8"))
                models = [str(i.get("title") or i.get("model_name") or "") for i in items if isinstance(i, dict)]
                try:
                    with _opener(base).open(f"{base}/sdapi/v1/samplers", timeout=10) as resp:
                        s_items = json.loads(resp.read().decode("utf-8"))
                    samplers = [str(i.get("name") or "") for i in s_items if isinstance(i, dict)]
                except Exception:
                    pass
                try:
                    with _opener(base).open(f"{base}/sdapi/v1/loras", timeout=10) as resp:
                        l_items = json.loads(resp.read().decode("utf-8"))
                    loras = [str(i.get("name") or "") for i in l_items if isinstance(i, dict)]
                except Exception:
                    pass
            elif provider == "comfyui":
                base = url or "http://127.0.0.1:8188"
                with _opener(base).open(f"{base}/object_info/CheckpointLoaderSimple", timeout=10) as resp:
                    info = json.loads(resp.read().decode("utf-8"))
                ckpts = (
                    info.get("CheckpointLoaderSimple", {})
                    .get("input", {})
                    .get("required", {})
                    .get("ckpt_name", [[]])
                )
                if ckpts and isinstance(ckpts[0], list):
                    models.extend(str(m) for m in ckpts[0])
                try:
                    with _opener(base).open(f"{base}/object_info/UNETLoader", timeout=8) as resp:
                        u_info = json.loads(resp.read().decode("utf-8"))
                    unets = u_info.get("UNETLoader", {}).get("input", {}).get("required", {}).get("unet_name", [[]])
                    if unets and isinstance(unets[0], list):
                        for m in unets[0]:
                            if str(m) not in models:
                                models.append(str(m))
                except Exception:
                    pass
                try:
                    with _opener(base).open(f"{base}/object_info/KSampler", timeout=8) as resp:
                        k_info = json.loads(resp.read().decode("utf-8"))
                    samp = k_info.get("KSampler", {}).get("input", {}).get("required", {}).get("sampler_name", [[]])
                    if samp and isinstance(samp[0], list):
                        samplers = [str(x) for x in samp[0]]
                except Exception:
                    pass
            elif provider == "sd_cpp":
                candidate = Path(model) if model else None
                search_dir = candidate if (candidate and candidate.is_dir()) else (candidate.parent if candidate and candidate.parent.is_dir() else None)
                if search_dir is not None:
                    for ext in ("*.gguf", "*.safetensors", "*.ckpt"):
                        models.extend(str(p) for p in sorted(search_dir.glob(ext))[:60])
            elif provider == "openai":
                base = (url or "https://api.openai.com/v1").rstrip("/")
                if "127.0.0.1" in base or "localhost" in base or api_key:
                    headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
                    req = urllib.request.Request(f"{base}/models", headers=headers)
                    with _opener(base).open(req, timeout=10) as resp:
                        data = json.loads(resp.read().decode("utf-8"))
                    models = [str(m.get("id") or "") for m in (data.get("data") or []) if isinstance(m, dict) and m.get("id")]
                else:
                    models = ["gpt-image-1", "dall-e-3"]
            else:
                models = ["flux", "turbo", "flux-realism", "flux-anime", "gptimage"]
        except Exception as exc:
            error = _redact(str(exc), api_key)[:260]
        return {
            "provider": provider,
            "models": [m for m in models if m],
            "samplers": [s for s in samplers if s],
            "loras": [l for l in loras if l],
            "error": error,
        }

    return await asyncio.to_thread(_discover)


async def build_scene_image_prompt(
    mode: str,
    character_card: dict[str, Any] | None,
    recent_messages: list[dict[str, str]],
    settings: dict[str, Any],
) -> str:
    """Turn recent roleplay context and character appearance into a Stable Diffusion prompt."""
    clean_mode = (mode or "scene").strip().lower()
    data = (character_card or {}).get("data", {}) if isinstance(character_card, dict) else {}
    char_name = str(data.get("name") or "Companion").strip()
    char_desc = str(data.get("description") or "").strip()[:700]
    user_name = str(settings.get("user_name") or "User").strip()
    user_desc = str(settings.get("persona_description") or "").strip()[:500]

    convo = "\n".join(
        f"{user_name if m.get('role') == 'user' else char_name}: {str(m.get('content') or '')[:350]}"
        for m in recent_messages[-6:]
        if str(m.get("content") or "").strip()
    )
    focus = {
        "you": f"Focus visually on {char_name}'s appearance, expression, pose, and outfit.",
        "char": f"Focus visually on {char_name}'s appearance, expression, pose, and outfit.",
        "me": f"Focus visually on {user_name}'s appearance and perspective.",
        "user": f"Focus visually on {user_name}'s appearance and perspective.",
        "background": "Focus ONLY on the scenery, setting, architecture, and atmosphere (no people).",
        "bg": "Focus ONLY on the scenery, setting, architecture, and atmosphere (no people).",
        "last": "Illustrate the exact visual moment from the very last message.",
    }.get(clean_mode, f"Illustrate the current scene between {char_name} and {user_name}.")

    sys_msg = (
        "Write a single-line comma-separated Stable Diffusion / Flux image generation prompt under 65 words. "
        "Include subject, appearance, pose/expression, lighting, setting, and camera framing. "
        "Return ONLY the prompt text with no quotes, explanations, or markdown."
    )
    user_msg = (
        f"Goal: {focus}\n"
        f"Character ({char_name}): {char_desc or 'N/A'}\n"
        f"User ({user_name}): {user_desc or 'N/A'}\n"
        f"Recent messages:\n{convo or '(start of conversation)'}"
    )

    def _ask() -> str:
        model = str(settings.get("model") or "").strip()
        backend = str(settings.get("backend") or "litellm").strip()
        if model and backend == "litellm":
            try:
                import litellm

                kw: dict[str, Any] = {
                    "model": model,
                    "messages": [{"role": "system", "content": sys_msg}, {"role": "user", "content": user_msg}],
                    "temperature": 0.4,
                    "max_tokens": 160,
                    "drop_params": True,
                    "timeout": 30,
                }
                if settings.get("api_base"):
                    kw["api_base"] = settings["api_base"]
                if settings.get("api_key"):
                    kw["api_key"] = settings["api_key"]
                elif model.startswith(("lm_studio/", "openai/", "ollama/", "hosted_vllm/")):
                    kw["api_key"] = "not-needed"
                resp = litellm.completion(**kw)
                text = str((resp.choices[0].message.content or "")).strip().strip('"').replace("\n", ", ")
                if text:
                    return text[:900]
            except Exception:
                pass
        if bool(settings.get("image_fallback_free", True)):
            try:
                body = json.dumps(
                    {
                        "model": "openai",
                        "messages": [{"role": "system", "content": sys_msg}, {"role": "user", "content": user_msg}],
                        "max_tokens": 160,
                    }
                ).encode("utf-8")
                req = urllib.request.Request(
                    "https://text.pollinations.ai/openai",
                    data=body,
                    headers={"Content-Type": "application/json", "User-Agent": "SillyCompanion/0.3"},
                    method="POST",
                )
                with urllib.request.urlopen(req, timeout=25) as resp:
                    data = json.loads(resp.read().decode("utf-8"))
                choices = data.get("choices") or []
                text = str(((choices[0].get("message") or {}).get("content") or "")).strip().strip('"') if choices else ""
                if text:
                    return text[:900]
            except Exception:
                pass
        snippet = recent_messages[-1].get("content", "")[:180] if recent_messages else ""
        return _join_prompt(f"{char_name}, cinematic lighting, detailed illustration", snippet, "")

    return await asyncio.to_thread(_ask)


async def translate_text(
    text: str,
    target_lang: str,
    settings: dict[str, Any],
) -> dict[str, Any]:
    """Translate text via LibreTranslate, DeepL, or the active LLM."""
    clean = (text or "").strip()[:12000]
    if not clean:
        raise ValueError("Nothing to translate.")
    lang = (target_lang or str(settings.get("translate_target_lang") or "en")).strip() or "en"
    provider = str(settings.get("translate_provider") or "llm").strip().lower()
    url = str(settings.get("translate_url") or "").strip().rstrip("/")
    api_key = str(settings.get("translate_api_key") or "").strip()

    if provider == "libretranslate":
        def _lt() -> str:
            endpoint = f"{url or 'http://127.0.0.1:5000'}/translate"
            payload: dict[str, Any] = {"q": clean, "source": "auto", "target": lang, "format": "text"}
            if api_key:
                payload["api_key"] = api_key
            req = urllib.request.Request(endpoint, data=json.dumps(payload).encode("utf-8"), headers={"Content-Type": "application/json"}, method="POST")
            with _opener(endpoint).open(req, timeout=30) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            return str(data.get("translatedText") or "")

        out = await asyncio.to_thread(_lt)
        return {"text": out, "target_lang": lang, "provider": "libretranslate"}

    if provider == "deepl":
        if not api_key:
            raise ValueError("Set your DeepL API key in Workbench translation settings.")

        def _dl() -> str:
            endpoint = url or ("https://api-free.deepl.com/v2/translate" if api_key.endswith(":fx") else "https://api.deepl.com/v2/translate")
            form = urllib.parse.urlencode({"text": clean, "target_lang": lang.upper()}).encode("utf-8")
            req = urllib.request.Request(
                endpoint,
                data=form,
                headers={"Authorization": f"DeepL-Auth-Key {api_key}", "Content-Type": "application/x-www-form-urlencoded"},
                method="POST",
            )
            try:
                with urllib.request.urlopen(req, timeout=30) as resp:
                    data = json.loads(resp.read().decode("utf-8"))
                return str(((data.get("translations") or [{}])[0]).get("text") or "")
            except Exception as exc:
                raise RuntimeError(_redact(str(exc), api_key)) from exc

        out = await asyncio.to_thread(_dl)
        return {"text": out, "target_lang": lang, "provider": "deepl"}

    # Fallback: use LiteLLM with current model
    import litellm

    def _llm() -> str:
        kw: dict[str, Any] = {
            "model": str(settings.get("model") or "lm_studio/google/gemma-4-e4b"),
            "messages": [
                {"role": "system", "content": f"Translate accurately to {lang}. Return ONLY the translated text."},
                {"role": "user", "content": clean},
            ],
            "temperature": 0.2,
            "max_tokens": 1200,
            "drop_params": True,
        }
        if settings.get("api_base"):
            kw["api_base"] = settings["api_base"]
        if settings.get("api_key"):
            kw["api_key"] = settings["api_key"]
        resp = litellm.completion(**kw)
        return str((resp.choices[0].message.content or "")).strip()

    out = await asyncio.to_thread(_llm)
    return {"text": out, "target_lang": lang, "provider": "llm"}


__all__ = [
    "generate_image",
    "discover_image_models",
    "build_scene_image_prompt",
    "render_comfy_workflow",
    "translate_text",
]
