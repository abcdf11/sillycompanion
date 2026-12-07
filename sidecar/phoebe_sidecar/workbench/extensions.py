"""Built-in Workbench Extensions: Image Generation (Pollinations/A1111/ComfyUI/OpenAI) and Translation."""

from __future__ import annotations

import asyncio
import base64
import json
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


async def generate_image(prompt: str, settings: dict[str, Any], out_dir: Path) -> dict[str, Any]:
    """Generate a PNG image from ``prompt`` and save it safely inside ``out_dir``."""
    clean = (prompt or "").strip()[:2000]
    if not clean:
        raise ValueError("Provide an image prompt.")
    out_dir.mkdir(parents=True, exist_ok=True)
    provider = str(settings.get("image_provider") or "pollinations").strip().lower()
    url = str(settings.get("image_url") or "").strip().rstrip("/")
    api_key = str(settings.get("image_api_key") or "").strip()
    model = str(settings.get("image_model") or "").strip()
    filename = f"img_{uuid.uuid4().hex[:12]}.png"
    target = out_dir / filename

    def _call() -> bytes:
        if provider == "a1111":
            endpoint = f"{url or 'http://127.0.0.1:7860'}/sdapi/v1/txt2img"
            body = json.dumps({"prompt": clean, "steps": 24, "width": 768, "height": 768}).encode("utf-8")
            req = urllib.request.Request(endpoint, data=body, headers={"Content-Type": "application/json"}, method="POST")
            with _opener(endpoint).open(req, timeout=120) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            images = data.get("images") or []
            if not images:
                raise RuntimeError("Automatic1111 returned no images.")
            return base64.b64decode(str(images[0]).split(",", 1)[-1])

        if provider == "comfyui":
            base = url or "http://127.0.0.1:8188"
            wf = {
                "prompt": {
                    "3": {"class_type": "KSampler", "inputs": {"seed": 42, "steps": 20, "cfg": 7.0, "sampler_name": "euler", "scheduler": "normal", "denoise": 1, "model": ["4", 0], "positive": ["6", 0], "negative": ["7", 0], "latent_image": ["5", 0]}},
                    "4": {"class_type": "CheckpointLoaderSimple", "inputs": {"ckpt_name": model or "v1-5-pruned-emaonly.safetensors"}},
                    "5": {"class_type": "EmptyLatentImage", "inputs": {"width": 512, "height": 512, "batch_size": 1}},
                    "6": {"class_type": "CLIPTextEncode", "inputs": {"text": clean, "clip": ["4", 1]}},
                    "7": {"class_type": "CLIPTextEncode", "inputs": {"text": "blurry, low quality", "clip": ["4", 1]}},
                    "8": {"class_type": "VAEDecode", "inputs": {"samples": ["3", 0], "vae": ["4", 2]}},
                    "9": {"class_type": "SaveImage", "inputs": {"filename_prefix": "SillyCompanion", "images": ["8", 0]}},
                }
            }
            req = urllib.request.Request(f"{base}/prompt", data=json.dumps(wf).encode("utf-8"), headers={"Content-Type": "application/json"}, method="POST")
            with _opener(base).open(req, timeout=30) as resp:
                queued = json.loads(resp.read().decode("utf-8"))
            pid = queued.get("prompt_id")
            for _ in range(90):
                import time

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
                            q = urllib.parse.urlencode({"filename": info["filename"], "subfolder": info.get("subfolder", ""), "type": info.get("type", "output")})
                            with _opener(base).open(f"{base}/view?{q}", timeout=30) as img_resp:
                                return img_resp.read()
            raise RuntimeError("ComfyUI image generation timed out.")

        if provider == "openai":
            key = api_key or str(settings.get("api_key") or "").strip()
            if not key:
                raise ValueError("Set Image API key in Workbench settings for OpenAI image generation.")
            endpoint = f"{url or 'https://api.openai.com/v1'}/images/generations"
            body = json.dumps({"model": model or "gpt-image-1", "prompt": clean, "size": "1024x1024", "response_format": "b64_json"}).encode("utf-8")
            req = urllib.request.Request(endpoint, data=body, headers={"Content-Type": "application/json", "Authorization": f"Bearer {key}"}, method="POST")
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

        # Default: Pollinations (zero-config free endpoint)
        endpoint = f"https://image.pollinations.ai/prompt/{urllib.parse.quote(clean)}?nologo=true&width=768&height=768"
        req = urllib.request.Request(endpoint, headers={"User-Agent": "SillyCompanion/0.3"})
        with urllib.request.urlopen(req, timeout=60) as resp:
            return resp.read()

    raw = await asyncio.to_thread(_call)
    target.write_bytes(raw)
    return {"filename": filename, "prompt": clean, "provider": provider, "bytes": len(raw)}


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


__all__ = ["generate_image", "translate_text"]
