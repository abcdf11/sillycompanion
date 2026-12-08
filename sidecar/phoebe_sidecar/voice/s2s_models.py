"""Local full-duplex speech-to-speech model registry (Haru-4B, speech.cpp GGUF, Moshi)."""

from __future__ import annotations

import json
import re
import time
import uuid
from pathlib import Path
from typing import Any

from ..live_profiles import DEFAULT_ENDPOINTS

VALID_S2S_ENGINES = ("haru_gguf", "haru_hf", "moshi_local", "custom_s2s")
AUDIO_EXTS = {".wav", ".mp3", ".flac", ".ogg"}
_UNSAFE_CMD_RE = re.compile(r"[&|;><`$\r\n\x00]")

_ENGINE_DEFAULTS: dict[str, tuple[str, str]] = {
    "haru_gguf": ("speech_cpp", DEFAULT_ENDPOINTS["speech_cpp"]),
    "haru_hf": ("haru", DEFAULT_ENDPOINTS["haru"]),
    "moshi_local": ("moshi", DEFAULT_ENDPOINTS["moshi"]),
    "custom_s2s": ("haru", DEFAULT_ENDPOINTS["haru"]),
}


class LocalS2sError(ValueError):
    """Raised when a local speech-to-speech model registration is invalid."""


def detect_s2s_engine(model_path: str = "", name: str = "") -> str:
    """Infer full-duplex S2S runtime engine from a model path or name."""
    raw_path = (model_path or "").strip()
    low = f"{raw_path} {name}".lower()
    if raw_path:
        p = Path(raw_path)
        if p.suffix.lower() == ".gguf":
            return "moshi_local" if ("moshi" in low or "personaplex" in low) else "haru_gguf"
        if p.is_dir():
            if any(p.glob("*.gguf")):
                return "moshi_local" if ("moshi" in low or "personaplex" in low) else "haru_gguf"
            if (p / "config.json").is_file() or any(p.glob("*.safetensors")):
                return "moshi_local" if ("moshi" in low or "personaplex" in low) else "haru_hf"
    if "moshi" in low or "personaplex" in low:
        return "moshi_local"
    if "gguf" in low or "speech.cpp" in low:
        return "haru_gguf"
    if "haru" in low:
        return "haru_hf"
    return "custom_s2s"


def _safe_id(raw: str | None) -> str:
    if not raw:
        return f"s2s_{uuid.uuid4().hex[:12]}"
    clean = re.sub(r"[^A-Za-z0-9._-]+", "-", raw.strip()).strip("-.")
    if not clean or clean in (".", ".."):
        return f"s2s_{uuid.uuid4().hex[:12]}"
    return clean[:80]


class LocalS2sModelStore:
    """Manages linked local speech-to-speech model profiles (zero weight duplication)."""

    def __init__(self, root: Path) -> None:
        self.root = root.resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        self.manifest_path = self.root / "manifest.json"

    def _load(self) -> list[dict[str, Any]]:
        if not self.manifest_path.is_file():
            return []
        try:
            raw = json.loads(self.manifest_path.read_text(encoding="utf-8"))
        except (OSError, ValueError, TypeError):
            return []
        if not isinstance(raw, list):
            return []
        return [item for item in raw if isinstance(item, dict) and item.get("id")]

    def _save(self, items: list[dict[str, Any]]) -> None:
        tmp = self.manifest_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(items, indent=2, ensure_ascii=False), encoding="utf-8")
        tmp.replace(self.manifest_path)

    @staticmethod
    def _public_view(m: dict[str, Any]) -> dict[str, Any]:
        eng = str(m.get("engine") or "haru_gguf")
        default_proto, default_ep = _ENGINE_DEFAULTS.get(eng, ("haru", DEFAULT_ENDPOINTS["haru"]))
        return {
            "id": str(m.get("id") or ""),
            "name": str(m.get("name") or "Local S2S Model"),
            "engine": eng,
            "protocol": str(m.get("protocol") or default_proto),
            "endpoint": str(m.get("endpoint") or default_ep),
            "model_path": str(m.get("model_path") or ""),
            "server_command": str(m.get("server_command") or ""),
            "ref_audio_path": str(m.get("ref_audio_path") or ""),
            "sample_rate": int(m.get("sample_rate") or 24000),
            "frame_ms": int(m.get("frame_ms") or 133),
            "full_duplex": bool(m.get("full_duplex", True)),
            "created_at": float(m.get("created_at") or 0),
            "updated_at": float(m.get("updated_at") or 0),
        }

    def list_models(self) -> list[dict[str, Any]]:
        return [self._public_view(m) for m in self._load()]

    def get_model(self, model_id: str) -> dict[str, Any] | None:
        clean = _safe_id(model_id)
        for item in self._load():
            if item.get("id") == clean:
                return self._public_view(item)
        return None

    def register_model(
        self,
        *,
        model_path: str = "",
        name: str = "",
        engine: str = "auto",
        server_command: str = "",
        ref_audio_path: str = "",
        endpoint: str = "",
        sample_rate: int = 24000,
        frame_ms: int = 133,
        full_duplex: bool = True,
    ) -> dict[str, Any]:
        clean_path = (model_path or "").strip()
        if clean_path:
            mp = Path(clean_path).expanduser()
            if not mp.exists():
                raise LocalS2sError(f"Model path does not exist: {clean_path}")
            clean_path = str(mp.resolve())

        clean_ref = (ref_audio_path or "").strip()
        if clean_ref:
            rp = Path(clean_ref).expanduser()
            if not rp.is_file() or rp.suffix.lower() not in AUDIO_EXTS:
                raise LocalS2sError("Reference voice must be an existing .wav, .mp3, .flac, or .ogg file.")
            clean_ref = str(rp.resolve())

        clean_cmd = (server_command or "").strip()
        if clean_cmd and _UNSAFE_CMD_RE.search(clean_cmd):
            raise LocalS2sError("Server launch command contains disallowed shell characters.")

        clean_name = (name or "").strip()
        if not clean_name:
            clean_name = Path(clean_path).stem if clean_path else "Haru-4B Local"

        resolved_engine = (engine or "auto").strip().lower()
        if resolved_engine == "auto":
            resolved_engine = detect_s2s_engine(clean_path, clean_name)
        elif resolved_engine not in VALID_S2S_ENGINES:
            raise LocalS2sError(f"Unsupported S2S engine '{resolved_engine}'.")

        default_proto, default_ep = _ENGINE_DEFAULTS[resolved_engine]
        clean_ep = (endpoint or "").strip() or default_ep

        if not clean_path and not clean_ep:
            raise LocalS2sError("Provide a local model path (.gguf / folder) or a WebSocket endpoint.")

        now = time.time()
        entry = {
            "id": _safe_id(None),
            "name": clean_name[:120],
            "engine": resolved_engine,
            "protocol": default_proto,
            "endpoint": clean_ep[:1000],
            "model_path": clean_path,
            "server_command": clean_cmd[:1000],
            "ref_audio_path": clean_ref,
            "sample_rate": max(8000, min(48000, int(sample_rate or 24000))),
            "frame_ms": max(20, min(500, int(frame_ms or 133))),
            "full_duplex": bool(full_duplex),
            "created_at": now,
            "updated_at": now,
        }
        items = self._load()
        items.append(entry)
        self._save(items)
        return self._public_view(entry)

    def delete_model(self, model_id: str) -> bool:
        clean = _safe_id(model_id)
        items = self._load()
        kept = [m for m in items if m.get("id") != clean]
        if len(kept) == len(items):
            return False
        self._save(kept)
        return True


__all__ = ["LocalS2sError", "LocalS2sModelStore", "VALID_S2S_ENGINES", "detect_s2s_engine"]
