"""Local TTS model storage and auto-detection (Piper ONNX, Kokoro ONNX, GPT-SoVITS reference)."""

from __future__ import annotations

import io
import json
import re
import shutil
import stat
import time
import uuid
import zipfile
from pathlib import Path
from typing import Any

MAX_TTS_MODEL_BYTES = 512 * 1024 * 1024  # 512 MiB cap for uploaded weights/archives
ALLOWED_EXTS = {".onnx", ".json", ".bin", ".npz", ".txt", ".wav", ".mp3", ".flac", ".ogg", ".ckpt", ".pth"}
AUDIO_EXTS = {".wav", ".mp3", ".flac", ".ogg"}
VALID_ENGINES = ("piper_onnx", "kokoro_onnx", "gpt_sovits_ref")
_SAFE_SEGMENT_RE = re.compile(r"^[A-Za-z0-9._ -]+$")


class LocalTtsError(ValueError):
    """Raised when a local TTS import, path registration, or lookup is invalid."""


def detect_tts_engine(filenames: list[str], name: str = "") -> str:
    """Infer local TTS engine from filenames and optional model name."""
    low_files = [f.lower() for f in filenames]
    low_name = (name or "").lower()
    has_onnx = any(f.endswith(".onnx") for f in low_files)
    has_voices = any(("voice" in f and (f.endswith(".bin") or f.endswith(".npz") or f.endswith(".json"))) for f in low_files)
    has_audio = any(Path(f).suffix.lower() in AUDIO_EXTS for f in low_files)
    if has_onnx and (has_voices or "kokoro" in low_name or any("kokoro" in f for f in low_files)):
        return "kokoro_onnx"
    if has_onnx:
        return "piper_onnx"
    if has_audio:
        return "gpt_sovits_ref"
    raise LocalTtsError(
        "Could not detect a supported TTS model. Provide a Piper/Kokoro .onnx file or a reference audio file (.wav/.mp3/.flac/.ogg)."
    )


def _clean_rel_parts(raw: str) -> list[str]:
    norm = raw.replace("\\", "/").strip("/")
    if not norm or ":" in norm.split("/")[0]:
        raise LocalTtsError(f"Unsafe path in TTS package: {raw!r}")
    parts = [p for p in norm.split("/") if p]
    if any(p in (".", "..") or not _SAFE_SEGMENT_RE.match(p) for p in parts):
        raise LocalTtsError(f"Unsafe filename in TTS package: {raw!r}")
    return parts


def _detect_roles(rel_paths: list[str]) -> dict[str, str]:
    sorted_paths = sorted(rel_paths)
    model_file = next((p for p in sorted_paths if p.lower().endswith(".onnx")), "")
    voices_file = next(
        (
            p
            for p in sorted_paths
            if ("voice" in Path(p).name.lower() and Path(p).suffix.lower() in (".bin", ".npz", ".json"))
            or Path(p).suffix.lower() in (".bin", ".npz")
        ),
        "",
    )
    config_file = next(
        (
            p
            for p in sorted_paths
            if p.lower().endswith(".onnx.json")
            or (p.lower().endswith(".json") and p != voices_file and Path(p).name.lower() != "manifest.json")
        ),
        "",
    )
    ref_audio_file = next((p for p in sorted_paths if Path(p).suffix.lower() in AUDIO_EXTS), "")
    return {
        "model_file": model_file,
        "config_file": config_file,
        "voices_file": voices_file,
        "ref_audio_file": ref_audio_file,
    }


def _safe_id(raw: str | None) -> str:
    if not raw:
        return f"tts_{uuid.uuid4().hex[:12]}"
    clean = re.sub(r"[^A-Za-z0-9._-]+", "-", raw.strip()).strip("-.")
    if not clean or clean in (".", ".."):
        return f"tts_{uuid.uuid4().hex[:12]}"
    return clean[:80]


class LocalTtsModelStore:
    """Manages imported and linked local TTS models on disk."""

    def __init__(self, root: Path) -> None:
        self.root = root.resolve()
        self.root.mkdir(parents=True, exist_ok=True)

    def _model_dir(self, model_id: str) -> Path:
        clean_id = _safe_id(model_id)
        target = (self.root / clean_id).resolve()
        if not target.is_relative_to(self.root) or target == self.root:
            raise LocalTtsError("Invalid TTS model ID.")
        return target

    def _public_view(self, m: dict[str, Any]) -> dict[str, Any]:
        return {
            "id": str(m.get("id") or ""),
            "name": str(m.get("name") or "Local TTS"),
            "engine": str(m.get("engine") or "piper_onnx"),
            "source": str(m.get("source") or "imported"),
            "voice": str(m.get("voice") or ""),
            "prompt_text": str(m.get("prompt_text") or ""),
            "lang": str(m.get("lang") or "en"),
            "files": list(m.get("files") or []),
            "model_file": str(m.get("model_file") or ""),
            "config_file": str(m.get("config_file") or ""),
            "voices_file": str(m.get("voices_file") or ""),
            "ref_audio_file": str(m.get("ref_audio_file") or ""),
            "total_bytes": int(m.get("total_bytes") or 0),
            "created_at": float(m.get("created_at") or 0.0),
            "updated_at": float(m.get("updated_at") or 0.0),
        }

    def list_models(self) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        if not self.root.is_dir():
            return out
        for child in self.root.iterdir():
            manifest_path = child / "manifest.json"
            if not child.is_dir() or not manifest_path.is_file():
                continue
            try:
                raw = json.loads(manifest_path.read_text(encoding="utf-8"))
                if isinstance(raw, dict):
                    out.append(self._public_view(raw))
            except Exception:
                continue
        out.sort(key=lambda item: item["updated_at"], reverse=True)
        return out

    def get_model(self, model_id: str) -> dict[str, Any] | None:
        if not model_id:
            return None
        try:
            mdir = self._model_dir(model_id)
        except LocalTtsError:
            return None
        mpath = mdir / "manifest.json"
        if not mpath.is_file():
            return None
        try:
            raw = json.loads(mpath.read_text(encoding="utf-8"))
            return raw if isinstance(raw, dict) else None
        except Exception:
            return None

    def resolve_paths(self, model: dict[str, Any]) -> dict[str, Path | None]:
        ext = model.get("external_paths")
        if isinstance(ext, dict) and ext:
            return {
                "model_path": Path(ext["model_path"]) if ext.get("model_path") else None,
                "config_path": Path(ext["config_path"]) if ext.get("config_path") else None,
                "voices_path": Path(ext["voices_path"]) if ext.get("voices_path") else None,
                "ref_audio_path": Path(ext["ref_audio_path"]) if ext.get("ref_audio_path") else None,
            }
        mdir = self._model_dir(str(model.get("id") or ""))

        def _under(rel: Any) -> Path | None:
            if not isinstance(rel, str) or not rel:
                return None
            p = (mdir / rel).resolve()
            return p if p.is_relative_to(mdir) else None

        return {
            "model_path": _under(model.get("model_file")),
            "config_path": _under(model.get("config_file")),
            "voices_path": _under(model.get("voices_file")),
            "ref_audio_path": _under(model.get("ref_audio_file")),
        }

    def _save_extracted_files(
        self,
        files: list[tuple[str, bytes]],
        *,
        name: str,
        engine: str = "auto",
        voice: str = "",
        prompt_text: str = "",
        lang: str = "en",
        model_id: str | None = None,
        append: bool = False,
    ) -> dict[str, Any]:
        if not files:
            raise LocalTtsError("Select at least one TTS model file.")
        mid = _safe_id(model_id)
        mdir = self._model_dir(mid)
        existing: dict[str, Any] = {}
        if append and (mdir / "manifest.json").is_file():
            existing = json.loads((mdir / "manifest.json").read_text(encoding="utf-8"))
        elif mdir.exists() and not append:
            shutil.rmtree(mdir, ignore_errors=True)
        mdir.mkdir(parents=True, exist_ok=True)

        total_bytes = sum(len(data) for _path, data in files)
        if existing:
            total_bytes += int(existing.get("total_bytes") or 0)
        if total_bytes > MAX_TTS_MODEL_BYTES:
            if not existing:
                shutil.rmtree(mdir, ignore_errors=True)
            raise LocalTtsError("Local TTS package exceeds the 512 MiB size limit.")

        saved_rel: list[str] = list(existing.get("files") or []) if existing else []
        for raw_rel, data in files:
            parts = _clean_rel_parts(raw_rel)
            ext = Path(parts[-1]).suffix.lower()
            if ext not in ALLOWED_EXTS:
                raise LocalTtsError(f"Unsupported TTS file extension: {parts[-1]!r}")
            dest = (mdir / Path(*parts)).resolve()
            if not dest.is_relative_to(mdir):
                raise LocalTtsError("Invalid TTS file destination.")
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(data)
            rel_str = "/".join(parts)
            if rel_str not in saved_rel:
                saved_rel.append(rel_str)

        clean_name = (name or str(existing.get("name") or "") or Path(saved_rel[0]).stem).strip()[:120] or "Local TTS"
        chosen_engine = engine.strip().lower() if engine else "auto"
        if chosen_engine == "auto":
            chosen_engine = detect_tts_engine(saved_rel, clean_name)
        elif chosen_engine not in VALID_ENGINES:
            raise LocalTtsError(f"Unsupported TTS engine: {engine!r}")

        roles = _detect_roles(saved_rel)
        now = time.time()
        manifest: dict[str, Any] = {
            "id": mid,
            "name": clean_name,
            "engine": chosen_engine,
            "source": "imported",
            "voice": (voice or str(existing.get("voice") or "")).strip()[:200],
            "prompt_text": (prompt_text or str(existing.get("prompt_text") or "")).strip()[:2000],
            "lang": (lang or str(existing.get("lang") or "en")).strip()[:40] or "en",
            "files": saved_rel,
            "model_file": roles["model_file"],
            "config_file": roles["config_file"],
            "voices_file": roles["voices_file"],
            "ref_audio_file": roles["ref_audio_file"],
            "external_paths": {},
            "total_bytes": sum((mdir / rel).stat().st_size for rel in saved_rel if (mdir / rel).is_file()),
            "created_at": float(existing.get("created_at") or now),
            "updated_at": now,
        }
        (mdir / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
        return self._public_view(manifest)

    def import_zip(
        self,
        zip_bytes: bytes,
        *,
        name: str = "",
        engine: str = "auto",
        voice: str = "",
        prompt_text: str = "",
        lang: str = "en",
        model_id: str | None = None,
    ) -> dict[str, Any]:
        if len(zip_bytes) > MAX_TTS_MODEL_BYTES:
            raise LocalTtsError("TTS archive exceeds the 512 MiB limit.")
        try:
            zf = zipfile.ZipFile(io.BytesIO(zip_bytes))
        except zipfile.BadZipFile as exc:
            raise LocalTtsError("Invalid .zip TTS archive.") from exc

        entries: list[tuple[list[str], bytes]] = []
        running_size = 0
        with zf:
            for info in zf.infolist():
                if info.is_dir():
                    continue
                if stat.S_ISLNK(info.external_attr >> 16):
                    raise LocalTtsError(f"Symlinks are not allowed in TTS archives: {info.filename!r}")
                parts = _clean_rel_parts(info.filename)
                if parts[0] == "__MACOSX" or parts[-1].startswith("._") or parts[-1] == ".DS_Store":
                    continue
                ext = Path(parts[-1]).suffix.lower()
                if ext not in ALLOWED_EXTS:
                    continue
                running_size += info.file_size
                if running_size > MAX_TTS_MODEL_BYTES:
                    raise LocalTtsError("Uncompressed TTS archive exceeds the 512 MiB limit.")
                data = zf.read(info)
                entries.append((parts, data))

        if not entries:
            raise LocalTtsError("Archive contains no supported .onnx, config .json, or audio files.")

        top_dirs = {parts[0] for parts, _ in entries}
        if len(top_dirs) == 1 and all(len(parts) > 1 for parts, _ in entries):
            entries = [(parts[1:], data) for parts, data in entries]

        files = [("/".join(parts), data) for parts, data in entries]
        return self._save_extracted_files(
            files,
            name=name,
            engine=engine,
            voice=voice,
            prompt_text=prompt_text,
            lang=lang,
            model_id=model_id,
            append=False,
        )

    def import_files(
        self,
        files: list[tuple[str, bytes]],
        *,
        name: str = "",
        engine: str = "auto",
        voice: str = "",
        prompt_text: str = "",
        lang: str = "en",
        model_id: str | None = None,
        append: bool = False,
    ) -> dict[str, Any]:
        return self._save_extracted_files(
            files,
            name=name,
            engine=engine,
            voice=voice,
            prompt_text=prompt_text,
            lang=lang,
            model_id=model_id,
            append=append,
        )

    def register_local_path(
        self,
        *,
        model_path: str,
        name: str = "",
        engine: str = "auto",
        config_path: str = "",
        voices_path: str = "",
        voice: str = "",
        prompt_text: str = "",
        lang: str = "en",
    ) -> dict[str, Any]:
        src = Path((model_path or "").strip()).expanduser()
        if not src.exists():
            raise LocalTtsError(f"Path not found: {src}")

        resolved_model: Path | None = None
        resolved_cfg: Path | None = Path(config_path.strip()).expanduser() if config_path.strip() else None
        resolved_voices: Path | None = Path(voices_path.strip()).expanduser() if voices_path.strip() else None
        resolved_ref: Path | None = None
        discovered_names: list[str] = []

        if src.is_dir():
            candidates = sorted(p for p in src.rglob("*") if p.is_file() and p.suffix.lower() in ALLOWED_EXTS)
            if not candidates:
                raise LocalTtsError(f"No supported TTS files found inside {src}")
            discovered_names = [p.name for p in candidates]
            roles = _detect_roles([str(p.relative_to(src)).replace("\\", "/") for p in candidates])
            if roles["model_file"]:
                resolved_model = src / roles["model_file"]
            if roles["config_file"] and resolved_cfg is None:
                resolved_cfg = src / roles["config_file"]
            if roles["voices_file"] and resolved_voices is None:
                resolved_voices = src / roles["voices_file"]
            if roles["ref_audio_file"]:
                resolved_ref = src / roles["ref_audio_file"]
        else:
            ext = src.suffix.lower()
            if ext not in ALLOWED_EXTS:
                raise LocalTtsError(f"Unsupported TTS file extension: {src.suffix}")
            discovered_names = [src.name]
            if ext == ".onnx":
                resolved_model = src
                sibling_cfg = Path(str(src) + ".json")
                if resolved_cfg is None and sibling_cfg.is_file():
                    resolved_cfg = sibling_cfg
                    discovered_names.append(sibling_cfg.name)
                for pat in ("voices*.bin", "voices*.npz", "voices*.json"):
                    hit = next(src.parent.glob(pat), None)
                    if resolved_voices is None and hit and hit.is_file():
                        resolved_voices = hit
                        discovered_names.append(hit.name)
            elif ext in AUDIO_EXTS:
                resolved_ref = src
            else:
                raise LocalTtsError("Specify a .onnx model file, reference audio file, or model directory.")

        if resolved_cfg is not None and not resolved_cfg.is_file():
            raise LocalTtsError(f"Config file not found: {resolved_cfg}")
        if resolved_voices is not None and not resolved_voices.is_file():
            raise LocalTtsError(f"Voices file not found: {resolved_voices}")

        clean_name = (name or src.stem).strip()[:120] or "Local TTS"
        chosen_engine = engine.strip().lower() if engine else "auto"
        if chosen_engine == "auto":
            chosen_engine = detect_tts_engine(discovered_names, clean_name)
        elif chosen_engine not in VALID_ENGINES:
            raise LocalTtsError(f"Unsupported TTS engine: {engine!r}")

        mid = _safe_id(None)
        mdir = self._model_dir(mid)
        mdir.mkdir(parents=True, exist_ok=True)
        now = time.time()
        size_paths = [p for p in (resolved_model, resolved_cfg, resolved_voices, resolved_ref) if p and p.is_file()]
        manifest: dict[str, Any] = {
            "id": mid,
            "name": clean_name,
            "engine": chosen_engine,
            "source": "linked",
            "voice": voice.strip()[:200],
            "prompt_text": prompt_text.strip()[:2000],
            "lang": lang.strip()[:40] or "en",
            "files": [p.name for p in size_paths],
            "model_file": str(resolved_model) if resolved_model else "",
            "config_file": str(resolved_cfg) if resolved_cfg else "",
            "voices_file": str(resolved_voices) if resolved_voices else "",
            "ref_audio_file": str(resolved_ref) if resolved_ref else "",
            "external_paths": {
                "model_path": str(resolved_model) if resolved_model else "",
                "config_path": str(resolved_cfg) if resolved_cfg else "",
                "voices_path": str(resolved_voices) if resolved_voices else "",
                "ref_audio_path": str(resolved_ref) if resolved_ref else "",
            },
            "total_bytes": sum(p.stat().st_size for p in size_paths),
            "created_at": now,
            "updated_at": now,
        }
        (mdir / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
        return self._public_view(manifest)

    def delete_model(self, model_id: str) -> None:
        mdir = self._model_dir(model_id)
        if mdir.is_dir():
            shutil.rmtree(mdir, ignore_errors=True)


__all__ = [
    "LocalTtsError",
    "LocalTtsModelStore",
    "MAX_TTS_MODEL_BYTES",
    "VALID_ENGINES",
    "detect_tts_engine",
]
