"""Chat image attachments, multimodal wire encoding, and VLM / free-API captioning."""

from __future__ import annotations

import asyncio
import base64
import copy
import io
import json
import urllib.request
import uuid
from pathlib import Path
from typing import Any

MAX_ATTACHMENT_BYTES = 16 * 1024 * 1024
ALLOWED_IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".gif"}
_EXT_TO_MIME = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
    ".gif": "image/gif",
}


def detect_image_mime(data: bytes) -> tuple[str, str] | None:
    """Return ``(mime, ext)`` from magic bytes, or ``None`` if unsupported."""
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png", ".png"
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg", ".jpg"
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp", ".webp"
    if data.startswith((b"GIF87a", b"GIF89a")):
        return "image/gif", ".gif"
    return None


def image_dimensions(data: bytes) -> tuple[int, int]:
    """Return ``(width, height)`` using Pillow if installed, else ``(0, 0)``."""
    try:
        from PIL import Image

        with Image.open(io.BytesIO(data)) as im:
            return int(im.width), int(im.height)
    except Exception:
        return 0, 0


def save_attachment(data: bytes, filename: str, attachments_dir: Path) -> dict[str, Any]:
    """Validate and save an uploaded image inside ``attachments_dir``."""
    if not data:
        raise ValueError("Uploaded image is empty.")
    if len(data) > MAX_ATTACHMENT_BYTES:
        raise ValueError("Image exceeds the 16 MiB attachment limit.")
    detected = detect_image_mime(data)
    if detected is None:
        raise ValueError("Unsupported image format. Upload PNG, JPEG, WebP, or GIF.")
    mime, ext = detected
    attachments_dir.mkdir(parents=True, exist_ok=True)
    safe_name = f"att_{uuid.uuid4().hex[:12]}{ext}"
    (attachments_dir / safe_name).write_bytes(data)
    width, height = image_dimensions(data)
    return {
        "filename": safe_name,
        "original_name": Path((filename or "").replace("\\", "/")).name[:120],
        "mime": mime,
        "width": width,
        "height": height,
        "bytes": len(data),
        "kind": "attachment",
    }


def resolve_media_path(filename: str, base_dir: Path) -> Path:
    """Resolve an image filename inside ``base_dir`` preventing directory traversal."""
    clean = (filename or "").strip()
    if not clean or "/" in clean or "\\" in clean or Path(clean).name != clean:
        raise ValueError("Invalid media filename.")
    ext = Path(clean).suffix.lower()
    if ext not in ALLOWED_IMAGE_EXTS:
        raise ValueError("Unsupported image extension.")
    root = base_dir.resolve()
    target = (root / clean).resolve()
    if not target.is_relative_to(root):
        raise ValueError("Invalid media path.")
    if not target.is_file():
        raise FileNotFoundError(clean)
    return target


def encode_image_data_url(path: Path, max_edge: int = 1024, quality: int = 85) -> tuple[str, str]:
    """Read an image file, downscale if larger than ``max_edge``, and return ``(data_url, mime)``."""
    raw = path.read_bytes()
    detected = detect_image_mime(raw)
    fallback_mime = detected[0] if detected else _EXT_TO_MIME.get(path.suffix.lower(), "image/png")
    edge = max(256, min(2048, int(max_edge or 1024)))
    try:
        from PIL import Image

        with Image.open(io.BytesIO(raw)) as im:
            w, h = im.size
            if max(w, h) > edge:
                scale = edge / float(max(w, h))
                new_size = (max(1, int(w * scale)), max(1, int(h * scale)))
                im = im.resize(new_size, Image.Resampling.LANCZOS)
            has_alpha = im.mode in ("RGBA", "LA", "P") and "transparency" in im.info
            buf = io.BytesIO()
            if has_alpha or im.mode == "RGBA":
                im.save(buf, format="PNG", optimize=True)
                out_mime = "image/png"
            else:
                rgb = im.convert("RGB")
                rgb.save(buf, format="JPEG", quality=quality, optimize=True)
                out_mime = "image/jpeg"
            b64 = base64.b64encode(buf.getvalue()).decode("ascii")
            return f"data:{out_mime};base64,{b64}", out_mime
    except Exception:
        b64 = base64.b64encode(raw).decode("ascii")
        return f"data:{fallback_mime};base64,{b64}", fallback_mime


def _redact(text: str, *secrets: str) -> str:
    out = text
    for s in secrets:
        if s:
            out = out.replace(s, "[redacted]")
    return out


def _call_pollinations_vision(data_url: str, prompt: str) -> str:
    body = json.dumps(
        {
            "model": "openai",
            "messages": [
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": prompt},
                        {"type": "image_url", "image_url": {"url": data_url}},
                    ],
                }
            ],
            "max_tokens": 300,
        }
    ).encode("utf-8")
    req = urllib.request.Request(
        "https://text.pollinations.ai/openai",
        data=body,
        headers={"Content-Type": "application/json", "User-Agent": "SillyCompanion/0.3"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=45) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    choices = data.get("choices") or []
    text = str(((choices[0].get("message") or {}).get("content") or "")).strip() if choices else ""
    if not text:
        raise RuntimeError("Pollinations vision returned an empty caption.")
    return text[:2000]


async def caption_image(
    path: Path,
    settings: dict[str, Any],
    user_text: str = "",
    *,
    allow_main_model: bool = True,
) -> dict[str, Any]:
    """Describe ``path`` using configured VLM or fallback free Pollinations Vision API."""
    max_edge = max(256, min(2048, int(settings.get("vision_max_edge") or 1024)))
    data_url, _mime = await asyncio.to_thread(encode_image_data_url, path, max_edge)
    base_prompt = (
        str(settings.get("vision_prompt") or "").strip()
        or "Describe this image concisely and accurately for a conversation assistant (subjects, visible text, mood, setting)."
    )
    if user_text.strip():
        full_prompt = f"{base_prompt}\nUser context/question: {user_text.strip()[:400]}"
    else:
        full_prompt = base_prompt

    vision_model = str(settings.get("vision_model") or "").strip()
    main_model = str(settings.get("model") or "").strip() if allow_main_model and str(settings.get("backend") or "litellm") == "litellm" else ""
    target_model = vision_model or main_model
    api_base = str(settings.get("vision_api_base") or "").strip() or (
        str(settings.get("api_base") or "").strip() if not vision_model or target_model == main_model else ""
    )
    api_key = str(settings.get("vision_api_key") or "").strip() or str(settings.get("api_key") or "").strip()
    fallback_free = bool(settings.get("vision_fallback_free", True))

    def _run() -> dict[str, Any]:
        last_err = ""
        if target_model:
            try:
                import litellm

                kw: dict[str, Any] = {
                    "model": target_model,
                    "messages": [
                        {
                            "role": "user",
                            "content": [
                                {"type": "text", "text": full_prompt},
                                {"type": "image_url", "image_url": {"url": data_url}},
                            ],
                        }
                    ],
                    "temperature": 0.2,
                    "max_tokens": 350,
                    "drop_params": True,
                    "timeout": 60,
                }
                if api_base:
                    kw["api_base"] = api_base
                if api_key:
                    kw["api_key"] = api_key
                elif target_model.startswith(("lm_studio/", "openai/", "ollama/", "ollama_chat/", "hosted_vllm/")):
                    kw["api_key"] = "not-needed"
                resp = litellm.completion(**kw)
                text = str((resp.choices[0].message.content or "")).strip()
                if text:
                    return {
                        "caption": text[:2000],
                        "provider": target_model,
                        "fallback_used": False,
                        "fallback_reason": "",
                    }
                last_err = "Vision model returned an empty caption."
            except Exception as exc:
                last_err = _redact(str(exc), api_key)[:260]
        if fallback_free:
            caption = _call_pollinations_vision(data_url, full_prompt)
            return {
                "caption": caption,
                "provider": "pollinations-free",
                "fallback_used": bool(target_model),
                "fallback_reason": last_err,
            }
        raise RuntimeError(last_err or "No vision model configured and free Vision API fallback is disabled.")

    return await asyncio.to_thread(_run)


def is_vision_unsupported_error(exc: BaseException) -> bool:
    """Heuristically detect errors raised when a text-only LLM rejects image_url parts."""
    low = str(exc).lower()
    markers = (
        "vision",
        "image_url",
        "multimodal",
        "does not support image",
        "does not support images",
        "cannot read image",
        "no mmproj",
        "mmproj",
        "expected string",
        "content must be a string",
        "unsupported content type",
        "image input not supported",
    )
    return any(m in low for m in markers)


def sanitize_wire_for_preview(wire: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Return a copy of ``wire`` with base64 ``data:image/...`` strings redacted for Prompt Inspector."""
    cleaned = copy.deepcopy(wire)
    for msg in cleaned:
        content = msg.get("content")
        if isinstance(content, list):
            for part in content:
                if isinstance(part, dict) and part.get("type") == "image_url":
                    img = part.get("image_url")
                    if isinstance(img, dict):
                        url = str(img.get("url") or "")
                        if url.startswith("data:image/"):
                            kb = max(1, (len(url) * 3) // (4 * 1024))
                            img["url"] = f"[image data omitted (~{kb} KB)]"
    return cleaned


__all__ = [
    "MAX_ATTACHMENT_BYTES",
    "ALLOWED_IMAGE_EXTS",
    "detect_image_mime",
    "image_dimensions",
    "save_attachment",
    "resolve_media_path",
    "encode_image_data_url",
    "caption_image",
    "is_vision_unsupported_error",
    "sanitize_wire_for_preview",
]
