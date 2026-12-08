"""Modular AI song cover models, vocal conversion pipeline, and karaoke track store."""

from __future__ import annotations

import base64
import copy
import dataclasses
import io
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request
import uuid
import zipfile
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

MAX_COVER_MODEL_BYTES = 512 * 1024 * 1024  # 512 MiB cap for uploaded RVC/So-VITS/Seed-VC archives
MAX_SONG_INPUT_BYTES = 80 * 1024 * 1024    # 80 MiB cap for song input / track uploads
DEFAULT_AI_RVC_URL = "http://127.0.0.1:7860"
AI_RVC_REPO_URL = "https://github.com/mason369/AI-RVC"
VALID_COVER_ENGINES = ("ai_rvc", "rvc_v2", "sovits_svc", "seed_vc", "rvc_api")
VALID_F0_METHODS = ("rmvpe", "fcpe", "crepe", "harvest")
AUDIO_EXTS = {".wav", ".mp3", ".flac", ".ogg"}
MODEL_EXTS = {".pth", ".pt", ".onnx", ".index", ".json", ".ckpt", ".wav", ".mp3", ".flac", ".ogg"}
_SAFE_SEGMENT_RE = re.compile(r"^[A-Za-z0-9._ -]+$")
_UNSAFE_CMD_RE = re.compile(r"[&|;><`$\r\n\x00]")


@contextmanager
def _fairseq_py311_dataclass_compat() -> Iterator[None]:
    """Allow legacy fairseq/hydra dataclasses (mutable object defaults) on Python 3.11+."""
    orig = dataclasses._get_field  # type: ignore[attr-defined]
    saved_defaults: dict[tuple[str, str], Any] = {}
    saved_by_name: dict[str, Any] = {}

    def _compat_get_field(cls: type[Any], a_name: str, a_type: Any, default_kw_only: Any) -> Any:
        try:
            return orig(cls, a_name, a_type, default_kw_only)
        except ValueError as exc:
            mod = str(getattr(cls, "__module__", "") or "")
            msg = str(exc)
            if (
                mod.startswith(("fairseq", "hydra", "rvc_python"))
                and "mutable default" in msg
                and "default_factory" in msg
            ):
                val = getattr(cls, a_name, dataclasses.MISSING)
                if val is not dataclasses.MISSING:
                    saved_defaults[(cls.__name__, a_name)] = val
                    saved_by_name[a_name] = val

                    def _make(v: Any = val) -> Any:
                        try:
                            return copy.deepcopy(v)
                        except Exception:
                            return v

                    setattr(cls, a_name, dataclasses.field(default_factory=_make))
                    return orig(cls, a_name, a_type, default_kw_only)
            raise

    dataclasses._get_field = _compat_get_field  # type: ignore[attr-defined]
    cs_cls: Any = None
    orig_cs_store: Any = None
    try:
        try:
            from hydra.core.config_store import ConfigStore

            cs_cls = ConfigStore
            orig_cs_store = ConfigStore.store

            def _compat_cs_store(
                cs_self: Any,
                name: str,
                node: Any,
                *args: Any,
                **kwargs: Any,
            ) -> Any:
                if node is dataclasses.MISSING:
                    node = saved_defaults.get(
                        ("FairseqConfig", name),
                        saved_by_name.get(name, dataclasses.MISSING),
                    )
                    if node is dataclasses.MISSING:
                        return None
                return orig_cs_store(cs_self, name, node, *args, **kwargs)

            ConfigStore.store = _compat_cs_store  # type: ignore[method-assign]
        except Exception:
            cs_cls = None
            orig_cs_store = None

        yield
    finally:
        if cs_cls is not None and orig_cs_store is not None:
            cs_cls.store = orig_cs_store
        dataclasses._get_field = orig  # type: ignore[attr-defined]


STREAMING_PAD_SEC = 0.5


def _set_streaming_padding(pipeline: Any, pad_sec: float = STREAMING_PAD_SEC) -> None:
    """Shrink RVC's per-call reflect padding (3 s on large GPUs) for short live blocks.

    The streaming converter already supplies its own left context and discards the
    edges, so a whole-song padding only multiplies the work for every block.
    """
    if pipeline is None or getattr(pipeline, "_phoebe_stream_pad", None) == pad_sec:
        return
    try:
        sr = int(pipeline.sr)
        tgt_sr = int(round(pipeline.t_pad_tgt / max(pipeline.x_pad, 1e-9)))
        pipeline.x_pad = pad_sec
        pipeline.t_pad = int(sr * pad_sec)
        pipeline.t_pad2 = pipeline.t_pad * 2
        pipeline.t_pad_tgt = int(tgt_sr * pad_sec)
        pipeline._phoebe_stream_pad = pad_sec
    except Exception:  # pragma: no cover - defensive against rvc_python changes
        pass  # unexpected rvc_python layout: keep its default padding


class _CachedIndex:
    """Wraps a faiss index so ``reconstruct_n`` (a full-table copy) runs once."""

    def __init__(self, index: Any) -> None:
        self._index = index
        self._recon: dict[tuple[int, int], Any] = {}

    def reconstruct_n(self, start: int, n: int) -> Any:
        key = (int(start), int(n))
        if key not in self._recon:
            self._recon[key] = self._index.reconstruct_n(start, n)
        return self._recon[key]

    def __getattr__(self, name: str) -> Any:
        return getattr(self._index, name)


class _CachedFaiss:
    """faiss stand-in for the RVC pipeline that reuses indexes instead of rereading them per call."""

    def __init__(self, real: Any, max_entries: int = 3) -> None:
        self._real = real
        self._max = max_entries
        self._cache: dict[tuple[str, float, int], _CachedIndex] = {}

    def read_index(self, path: str, *args: Any) -> Any:
        try:
            st = os.stat(path)
            key = (os.path.abspath(path), st.st_mtime, st.st_size)
        except OSError:
            return self._real.read_index(path, *args)
        hit = self._cache.get(key)
        if hit is None:
            if len(self._cache) >= self._max:
                self._cache.pop(next(iter(self._cache)))
            hit = self._cache[key] = _CachedIndex(self._real.read_index(path, *args))
        return hit

    def __getattr__(self, name: str) -> Any:
        return getattr(self._real, name)


def _install_faiss_index_cache() -> None:
    try:
        import rvc_python.modules.vc.pipeline as _pipe_mod
    except Exception:
        return
    real = getattr(_pipe_mod, "faiss", None)
    if real is None or isinstance(real, _CachedFaiss):
        return
    _pipe_mod.faiss = _CachedFaiss(real)


def _import_rvc_inference() -> Any:
    """Import RVCInference with Python 3.11 fairseq dataclass + PyTorch 2.6 weights_only compat."""
    os.environ.setdefault("TORCH_FORCE_NO_WEIGHTS_ONLY_LOAD", "1")
    with _fairseq_py311_dataclass_compat():
        from rvc_python.infer import RVCInference  # optional lazy dependency

        return RVCInference


class SongCoverError(ValueError):
    """Raised when a song cover model, track import, or conversion request is invalid."""


def detect_cover_engine(filenames: list[str], name: str = "", api_url: str = "") -> str:
    """Infer voice-cover backend from uploaded/linked files, model name, or API endpoint."""
    low_files = [f.lower() for f in filenames if f]
    low_name = (name or "").lower()
    low_url = (api_url or "").lower().strip()
    has_weights = any(f.endswith((".pth", ".pt", ".onnx", ".ckpt")) for f in low_files)
    has_index = any(f.endswith(".index") for f in low_files)
    has_config = any(Path(f).name == "config.json" for f in low_files)
    has_audio = any(Path(f).suffix.lower() in AUDIO_EXTS for f in low_files)

    if low_url and not has_weights and not has_audio:
        if ":7860" in low_url or "ai-rvc" in low_name or "ai_rvc" in low_name or "gradio" in low_url:
            return "ai_rvc"
        return "rvc_api"
    if has_weights and ("ai-rvc" in low_name or "ai_rvc" in low_name or ":7860" in low_url):
        return "ai_rvc"
    if has_weights and (has_index or "rvc" in low_name or any("rvc" in f for f in low_files)):
        return "rvc_v2"
    if has_weights and (has_config or "sovits" in low_name or "so-vits" in low_name):
        return "sovits_svc"
    if has_weights:
        return "rvc_v2"
    if has_audio:
        return "seed_vc"
    if low_url:
        return "ai_rvc" if ":7860" in low_url else "rvc_api"
    raise SongCoverError(
        "Could not detect a song cover model. Upload or link an AI-RVC server (http://127.0.0.1:7860), RVC (.pth / .index), So-VITS-SVC (.pth + config.json), or reference clip (.wav)."
    )


def ping_ai_rvc(api_url: str = DEFAULT_AI_RVC_URL) -> dict[str, Any]:
    """Probe a mason369/AI-RVC Gradio server (or custom RVC endpoint) and discover endpoints."""
    base = (api_url or DEFAULT_AI_RVC_URL).strip().rstrip("/") or DEFAULT_AI_RVC_URL
    if not base.startswith(("http://", "https://")):
        return {"reachable": False, "url": base, "gradio": False, "endpoints": [], "error": "URL must start with http:// or https://"}
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    endpoints: list[str] = []
    for probe in (f"{base}/gradio_api/info", f"{base}/config", f"{base}/"):
        try:
            req = urllib.request.Request(probe, method="GET")
            with opener.open(req, timeout=4.0) as resp:
                if resp.status >= 400:
                    continue
                body = resp.read().decode("utf-8", errors="ignore")
                if probe.endswith("/gradio_api/info"):
                    parsed = json.loads(body)
                    named = parsed.get("named_endpoints") if isinstance(parsed, dict) else {}
                    if isinstance(named, dict):
                        endpoints = sorted(str(k) for k in named.keys())[:40]
                    return {"reachable": True, "url": base, "gradio": True, "endpoints": endpoints, "error": None}
                if probe.endswith("/config"):
                    parsed = json.loads(body)
                    deps = parsed.get("dependencies") if isinstance(parsed, dict) else []
                    if isinstance(deps, list):
                        for d in deps:
                            if isinstance(d, dict) and d.get("api_name"):
                                endpoints.append("/" + str(d["api_name"]).lstrip("/"))
                    return {"reachable": True, "url": base, "gradio": True, "endpoints": endpoints[:40], "error": None}
                return {"reachable": True, "url": base, "gradio": False, "endpoints": [], "error": None}
        except Exception:
            continue
    return {
        "reachable": False,
        "url": base,
        "gradio": False,
        "endpoints": [],
        "error": f"Could not reach AI-RVC at {base}. Start mason369/AI-RVC (`python run.py --host 127.0.0.1 --port 7860`).",
    }


def compute_wav_envelope(audio_path: Path, fps: int = 60) -> list[float]:
    """Return a normalized 0..1 loudness envelope for smooth avatar lip-sync while singing."""
    from .adapters import _audio_duration_and_envelope

    dur, env = _audio_duration_and_envelope(audio_path)
    if env:
        return env
    if dur > 0:
        return [0.35] * max(1, int(round(dur * fps)))
    return []


def parse_cover_command(template: str, vars_map: dict[str, str]) -> list[str]:
    """Tokenize a cover CLI template safely without shell evaluation."""
    raw = (template or "").strip()
    if not raw:
        return []
    if _UNSAFE_CMD_RE.search(raw):
        raise SongCoverError("Command template contains disallowed shell characters.")
    tokens = shlex.split(raw, posix=(sys.platform != "win32"))
    resolved: list[str] = []
    for tok in tokens:
        if len(tok) >= 2 and tok[0] == tok[-1] and tok[0] in ('"', "'"):
            tok = tok[1:-1]
        for key, val in vars_map.items():
            tok = tok.replace("{" + key + "}", val)
        if tok:
            resolved.append(tok)
    return resolved


def _clean_rel_parts(raw: str) -> list[str]:
    norm = raw.replace("\\", "/").strip("/")
    if not norm or ":" in norm.split("/")[0]:
        raise SongCoverError(f"Unsafe path in song cover package: {raw!r}")
    parts = [p for p in norm.split("/") if p]
    if any(p in (".", "..") or not _SAFE_SEGMENT_RE.match(p) for p in parts):
        raise SongCoverError(f"Unsafe filename in song cover package: {raw!r}")
    return parts


def _safe_id(prefix: str, raw: str | None = None) -> str:
    if not raw:
        return f"{prefix}_{uuid.uuid4().hex[:12]}"
    clean = re.sub(r"[^A-Za-z0-9._-]+", "-", raw.strip()).strip("-.")
    if not clean or clean in (".", ".."):
        return f"{prefix}_{uuid.uuid4().hex[:12]}"
    return clean[:80]


def _detect_roles(rel_paths: list[str]) -> dict[str, str]:
    sorted_paths = sorted(rel_paths)
    model_file = next((p for p in sorted_paths if Path(p).suffix.lower() in (".pth", ".pt", ".onnx", ".ckpt")), "")
    index_file = next((p for p in sorted_paths if p.lower().endswith(".index")), "")
    ref_audio_file = next((p for p in sorted_paths if Path(p).suffix.lower() in AUDIO_EXTS), "")
    return {
        "model_file": model_file,
        "index_file": index_file,
        "ref_audio_file": ref_audio_file,
    }


def _safe_filename(raw: str, fallback: str = "track.wav") -> str:
    base = Path(raw.replace("\\", "/")).name.strip()
    clean = re.sub(r"[^A-Za-z0-9._ -]+", "_", base).strip(" .")
    if not clean or Path(clean).suffix.lower() not in AUDIO_EXTS:
        ext = Path(base).suffix.lower()
        clean = f"{Path(fallback).stem}{ext if ext in AUDIO_EXTS else '.wav'}"
    return clean[:120]


class SongCoverStore:
    """Stores singing voice conversion models and generated/imported karaoke tracks."""

    def __init__(self, root: Path) -> None:
        self.root = root.resolve()
        self.models_dir = self.root / "models"
        self.tracks_dir = self.root / "tracks"
        self.tmp_dir = self.root / "tmp"
        self.models_dir.mkdir(parents=True, exist_ok=True)
        self.tracks_dir.mkdir(parents=True, exist_ok=True)
        self.tmp_dir.mkdir(parents=True, exist_ok=True)
        self.models_manifest = self.root / "models_manifest.json"
        self.tracks_manifest = self.root / "tracks_manifest.json"
        self._rvc_cache: tuple[str, str, Any] | None = None

    def release_rvc_cache(self) -> None:
        """Drop any cached RVC inference instance so idle VRAM/RAM stays low."""
        self._rvc_cache = None

    @staticmethod
    def _load_list(path: Path) -> list[dict[str, Any]]:
        if not path.is_file():
            return []
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError, TypeError):
            return []
        if not isinstance(raw, list):
            return []
        return [item for item in raw if isinstance(item, dict) and item.get("id")]

    @staticmethod
    def _save_list(path: Path, items: list[dict[str, Any]]) -> None:
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(items, indent=2, ensure_ascii=False), encoding="utf-8")
        tmp.replace(path)

    def _model_dir(self, model_id: str) -> Path:
        clean_id = _safe_id("scv", model_id)
        target = (self.models_dir / clean_id).resolve()
        if not target.is_relative_to(self.models_dir) or target == self.models_dir:
            raise SongCoverError("Invalid song cover model ID.")
        return target

    @staticmethod
    def _public_model(m: dict[str, Any]) -> dict[str, Any]:
        return {
            "id": str(m.get("id") or ""),
            "name": str(m.get("name") or "Voice Model"),
            "engine": str(m.get("engine") or "rvc_v2"),
            "source": str(m.get("source") or "imported"),
            "model_path": str(m.get("model_path") or ""),
            "index_path": str(m.get("index_path") or ""),
            "ref_audio_path": str(m.get("ref_audio_path") or ""),
            "api_url": str(m.get("api_url") or ""),
            "command_template": str(m.get("command_template") or ""),
            "default_pitch": int(m.get("default_pitch") or 0),
            "f0_method": str(m.get("f0_method") or "rmvpe"),
            "created_at": float(m.get("created_at") or 0),
            "updated_at": float(m.get("updated_at") or 0),
        }

    @staticmethod
    def _public_track(t: dict[str, Any]) -> dict[str, Any]:
        return {
            "id": str(t.get("id") or ""),
            "title": str(t.get("title") or "Untitled Track"),
            "filename": str(t.get("filename") or ""),
            "model_id": str(t.get("model_id") or ""),
            "model_name": str(t.get("model_name") or ""),
            "pitch_shift": int(t.get("pitch_shift") or 0),
            "duration_sec": float(t.get("duration_sec") or 0.0),
            "bytes": int(t.get("bytes") or 0),
            "created_at": float(t.get("created_at") or 0),
        }

    def list_models(self) -> list[dict[str, Any]]:
        return [self._public_model(m) for m in self._load_list(self.models_manifest)]

    def get_model(self, model_id: str) -> dict[str, Any] | None:
        clean = _safe_id("scv", model_id)
        for item in self._load_list(self.models_manifest):
            if item.get("id") == clean:
                return self._public_model(item)
        return None

    def delete_model(self, model_id: str) -> bool:
        clean = _safe_id("scv", model_id)
        items = self._load_list(self.models_manifest)
        target = next((m for m in items if m.get("id") == clean), None)
        if target is None:
            return False
        kept = [m for m in items if m.get("id") != clean]
        self._save_list(self.models_manifest, kept)
        if target.get("source") == "imported":
            mdir = (self.models_dir / clean).resolve()
            if mdir.is_relative_to(self.models_dir) and mdir.is_dir():
                shutil.rmtree(mdir, ignore_errors=True)
        return True

    def _validate_api_url(self, api_url: str) -> str:
        clean = (api_url or "").strip().rstrip("/")
        if clean and not clean.startswith(("http://", "https://")):
            raise SongCoverError("API URL must start with http:// or https://.")
        return clean[:1000]

    def register_model(
        self,
        *,
        name: str = "",
        engine: str = "auto",
        model_path: str = "",
        index_path: str = "",
        ref_audio_path: str = "",
        api_url: str = "",
        command_template: str = "",
        default_pitch: int = 0,
        f0_method: str = "rmvpe",
    ) -> dict[str, Any]:
        clean_model = (model_path or "").strip()
        if clean_model:
            mp = Path(clean_model).expanduser()
            if not mp.exists():
                raise SongCoverError(f"Model path does not exist: {clean_model}")
            clean_model = str(mp.resolve())

        clean_index = (index_path or "").strip()
        if clean_index:
            ip = Path(clean_index).expanduser()
            if not ip.is_file():
                raise SongCoverError(f"Index file does not exist: {clean_index}")
            clean_index = str(ip.resolve())

        clean_ref = (ref_audio_path or "").strip()
        if clean_ref:
            rp = Path(clean_ref).expanduser()
            if not rp.is_file() or rp.suffix.lower() not in AUDIO_EXTS:
                raise SongCoverError("Reference audio must be an existing .wav/.mp3/.flac/.ogg file.")
            clean_ref = str(rp.resolve())

        clean_api = self._validate_api_url(api_url)
        clean_cmd = (command_template or "").strip()
        if clean_cmd and _UNSAFE_CMD_RE.search(clean_cmd):
            raise SongCoverError("Command template contains disallowed shell characters.")

        if not any((clean_model, clean_ref, clean_api, clean_cmd)):
            raise SongCoverError("Provide a model path, reference audio clip, API URL, or CLI command template.")

        clean_name = (name or "").strip() or (
            Path(clean_model).stem if clean_model else (Path(clean_ref).stem if clean_ref else "RVC Cover Voice")
        )
        candidates = [p for p in (clean_model, clean_index, clean_ref) if p]
        resolved_engine = (engine or "auto").strip().lower()
        if resolved_engine == "auto":
            resolved_engine = detect_cover_engine(candidates, name=clean_name, api_url=clean_api)
        elif resolved_engine not in VALID_COVER_ENGINES:
            raise SongCoverError(f"Unsupported cover engine '{resolved_engine}'.")

        clean_f0 = (f0_method or "rmvpe").strip().lower()
        if clean_f0 not in VALID_F0_METHODS:
            clean_f0 = "rmvpe"

        now = time.time()
        entry = {
            "id": _safe_id("scv"),
            "name": clean_name[:120],
            "engine": resolved_engine,
            "source": "linked",
            "model_path": clean_model,
            "index_path": clean_index,
            "ref_audio_path": clean_ref,
            "api_url": clean_api,
            "command_template": clean_cmd[:1000],
            "default_pitch": max(-12, min(12, int(default_pitch or 0))),
            "f0_method": clean_f0,
            "created_at": now,
            "updated_at": now,
        }
        items = self._load_list(self.models_manifest)
        items.append(entry)
        self._save_list(self.models_manifest, items)
        return self._public_model(entry)

    def _save_imported_model(
        self,
        written_files: list[str],
        target_dir: Path,
        mid: str,
        *,
        name: str,
        engine: str,
        api_url: str,
        command_template: str,
        default_pitch: int,
        f0_method: str,
    ) -> dict[str, Any]:
        resolved_engine = (engine or "auto").strip().lower()
        if resolved_engine == "auto":
            resolved_engine = detect_cover_engine(written_files, name=name, api_url=api_url)
        elif resolved_engine not in VALID_COVER_ENGINES:
            raise SongCoverError(f"Unsupported cover engine '{resolved_engine}'.")

        roles = _detect_roles(written_files)
        clean_f0 = f0_method.strip().lower() if f0_method in VALID_F0_METHODS else "rmvpe"
        now = time.time()
        entry = {
            "id": mid,
            "name": (name or Path(written_files[0]).stem or "Cover Voice")[:120],
            "engine": resolved_engine,
            "source": "imported",
            "model_path": str(target_dir / roles["model_file"]) if roles["model_file"] else "",
            "index_path": str(target_dir / roles["index_file"]) if roles["index_file"] else "",
            "ref_audio_path": str(target_dir / roles["ref_audio_file"]) if roles["ref_audio_file"] else "",
            "api_url": self._validate_api_url(api_url),
            "command_template": (command_template or "").strip()[:1000],
            "default_pitch": max(-12, min(12, int(default_pitch or 0))),
            "f0_method": clean_f0,
            "created_at": now,
            "updated_at": now,
        }
        if entry["command_template"] and _UNSAFE_CMD_RE.search(entry["command_template"]):
            raise SongCoverError("Command template contains disallowed shell characters.")
        items = [m for m in self._load_list(self.models_manifest) if m.get("id") != mid]
        items.append(entry)
        self._save_list(self.models_manifest, items)
        return self._public_model(entry)

    def import_model_files(
        self,
        files: list[tuple[str, bytes]],
        *,
        name: str = "",
        engine: str = "auto",
        api_url: str = "",
        command_template: str = "",
        default_pitch: int = 0,
        f0_method: str = "rmvpe",
        model_id: str | None = None,
        append: bool = False,
    ) -> dict[str, Any]:
        if not files:
            raise SongCoverError("Select at least one song cover model file.")
        total = sum(len(data) for _, data in files)
        if total > MAX_COVER_MODEL_BYTES:
            raise SongCoverError("Uploaded cover model files exceed the 512 MiB limit.")
        mid = _safe_id("scv", model_id)
        target_dir = self._model_dir(mid)
        if not append and target_dir.exists():
            shutil.rmtree(target_dir, ignore_errors=True)
        target_dir.mkdir(parents=True, exist_ok=True)
        try:
            for raw_name, data in files:
                parts = _clean_rel_parts(raw_name)
                if Path(parts[-1]).suffix.lower() not in MODEL_EXTS:
                    raise SongCoverError(f"Unsupported cover model file type: {parts[-1]}")
                dest = (target_dir.joinpath(*parts)).resolve()
                if not dest.is_relative_to(target_dir):
                    raise SongCoverError("Unsafe path in upload.")
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_bytes(data)
            all_rel = [str(p.relative_to(target_dir)).replace("\\", "/") for p in target_dir.rglob("*") if p.is_file()]
            return self._save_imported_model(
                all_rel,
                target_dir,
                mid,
                name=name,
                engine=engine,
                api_url=api_url,
                command_template=command_template,
                default_pitch=default_pitch,
                f0_method=f0_method,
            )
        except Exception:
            if not append and target_dir.exists():
                shutil.rmtree(target_dir, ignore_errors=True)
            raise

    def import_model_zip(
        self,
        raw_zip: bytes,
        *,
        name: str = "",
        engine: str = "auto",
        api_url: str = "",
        command_template: str = "",
        default_pitch: int = 0,
        f0_method: str = "rmvpe",
    ) -> dict[str, Any]:
        if len(raw_zip) > MAX_COVER_MODEL_BYTES:
            raise SongCoverError("Cover model archive exceeds the 512 MiB limit.")
        extracted: list[tuple[str, bytes]] = []
        total_uncompressed = 0
        try:
            with zipfile.ZipFile(io.BytesIO(raw_zip)) as zf:
                for info in zf.infolist():
                    if info.is_dir():
                        continue
                    parts = _clean_rel_parts(info.filename)
                    if Path(parts[-1]).suffix.lower() not in MODEL_EXTS:
                        continue
                    total_uncompressed += info.file_size
                    if total_uncompressed > MAX_COVER_MODEL_BYTES * 2:
                        raise SongCoverError("Extracted archive exceeds size limit.")
                    extracted.append(("/".join(parts), zf.read(info.filename)))
        except zipfile.BadZipFile as exc:
            raise SongCoverError("Invalid .zip archive.") from exc
        if not extracted:
            raise SongCoverError("No supported cover model files (.pth, .index, .wav) found inside the .zip.")
        return self.import_model_files(
            extracted,
            name=name,
            engine=engine,
            api_url=api_url,
            command_template=command_template,
            default_pitch=default_pitch,
            f0_method=f0_method,
        )

    # -- Track library & cover generation -------------------------------
    def list_tracks(self) -> list[dict[str, Any]]:
        return sorted(
            (self._public_track(t) for t in self._load_list(self.tracks_manifest)),
            key=lambda item: item["created_at"],
            reverse=True,
        )

    def get_track(self, track_id: str) -> dict[str, Any] | None:
        clean = _safe_id("trk", track_id)
        for item in self._load_list(self.tracks_manifest):
            if item.get("id") == clean:
                return self._public_track(item)
        return None

    def resolve_track_path(self, filename: str) -> Path:
        safe = _safe_filename(filename)
        if safe != filename:
            raise SongCoverError("Invalid track filename.")
        target = (self.tracks_dir / safe).resolve()
        if not target.is_relative_to(self.tracks_dir) or not target.is_file():
            raise FileNotFoundError("Track audio file not found.")
        return target

    def delete_track(self, track_id: str) -> bool:
        clean = _safe_id("trk", track_id)
        items = self._load_list(self.tracks_manifest)
        target = next((t for t in items if t.get("id") == clean), None)
        if target is None:
            return False
        kept = [t for t in items if t.get("id") != clean]
        self._save_list(self.tracks_manifest, kept)
        fname = str(target.get("filename") or "")
        if fname:
            fp = (self.tracks_dir / Path(fname).name).resolve()
            if fp.is_relative_to(self.tracks_dir) and fp.is_file():
                try:
                    fp.unlink()
                except OSError:
                    pass
        return True

    def import_track(
        self,
        filename: str,
        raw: bytes,
        *,
        title: str = "",
        model_id: str = "",
        model_name: str = "Imported Track",
        pitch_shift: int = 0,
    ) -> dict[str, Any]:
        if not raw:
            raise SongCoverError("Audio file is empty.")
        if len(raw) > MAX_SONG_INPUT_BYTES:
            raise SongCoverError("Audio track exceeds the 80 MiB limit.")
        tid = _safe_id("trk")
        ext = Path(_safe_filename(filename)).suffix.lower()
        if ext not in AUDIO_EXTS:
            raise SongCoverError("Unsupported audio format. Use .wav, .mp3, .flac, or .ogg.")
        disk_name = f"{tid}{ext}"
        dest = (self.tracks_dir / disk_name).resolve()
        dest.write_bytes(raw)
        from .adapters import _audio_duration_and_envelope

        dur, _ = _audio_duration_and_envelope(dest)
        entry = {
            "id": tid,
            "title": ((title or Path(filename).stem) or "Karaoke Track").strip()[:120],
            "filename": disk_name,
            "model_id": model_id,
            "model_name": model_name[:120],
            "pitch_shift": int(pitch_shift),
            "duration_sec": round(float(dur or 0.0), 2),
            "bytes": len(raw),
            "created_at": time.time(),
        }
        items = self._load_list(self.tracks_manifest)
        items.append(entry)
        self._save_list(self.tracks_manifest, items)
        return self._public_track(entry)

    def _convert_audio_bytes(
        self,
        song_filename: str,
        song_bytes: bytes,
        *,
        model: dict[str, Any],
        pitch: int,
        idx_rate: float,
        f0: str,
        separate_vocals: bool,
        reuse_cache: bool = False,
    ) -> bytes:
        ext = Path(_safe_filename(song_filename)).suffix.lower()
        if ext not in AUDIO_EXTS:
            raise SongCoverError("Unsupported song audio format. Use .wav, .mp3, .flac, or .ogg.")
        run_id = uuid.uuid4().hex[:12]
        in_path = (self.tmp_dir / f"in_{run_id}{ext}").resolve()
        out_path = (self.tmp_dir / f"out_{run_id}.wav").resolve()
        in_path.write_bytes(song_bytes)

        try:
            if model.get("command_template"):
                argv = parse_cover_command(
                    model["command_template"],
                    {
                        "input_song": str(in_path),
                        "output_song": str(out_path),
                        "model_path": model.get("model_path") or "",
                        "index_path": model.get("index_path") or "",
                        "ref_audio": model.get("ref_audio_path") or "",
                        "pitch": str(pitch),
                        "index_rate": f"{idx_rate:.2f}",
                        "f0_method": f0,
                    },
                )
                subprocess.run(argv, check=True, timeout=600)
                if not out_path.is_file() or out_path.stat().st_size == 0:
                    raise SongCoverError("Cover CLI command finished without creating the output audio file.")
                return out_path.read_bytes()
            if model.get("engine") in ("rvc_v2", "sovits_svc") and model.get("model_path"):
                return self._run_local_rvc_python(
                    in_path,
                    out_path,
                    model=model,
                    pitch=pitch,
                    index_rate=idx_rate,
                    f0_method=f0,
                    separate_vocals=separate_vocals,
                    reuse_cache=reuse_cache,
                )
            if model.get("api_url"):
                try:
                    if model.get("engine") == "ai_rvc":
                        return self._call_ai_rvc_gradio(
                            model["api_url"],
                            in_path=in_path,
                            song_filename=song_filename,
                            song_bytes=song_bytes,
                            model=model,
                            pitch=pitch,
                            index_rate=idx_rate,
                            f0_method=f0,
                            separate_vocals=separate_vocals,
                        )
                    return self._call_cover_api(
                        model["api_url"],
                        song_filename=song_filename,
                        song_bytes=song_bytes,
                        model=model,
                        pitch=pitch,
                        index_rate=idx_rate,
                        f0_method=f0,
                        separate_vocals=separate_vocals,
                    )
                except SongCoverError:
                    local_pth = str(model.get("model_path") or "").strip()
                    if local_pth and Path(local_pth).is_file():
                        return self._run_local_rvc_python(
                            in_path,
                            out_path,
                            model=model,
                            pitch=pitch,
                            index_rate=idx_rate,
                            f0_method=f0,
                            separate_vocals=separate_vocals,
                            reuse_cache=reuse_cache,
                        )
                    raise
            return self._run_local_rvc_python(
                in_path,
                out_path,
                model=model,
                pitch=pitch,
                index_rate=idx_rate,
                f0_method=f0,
                separate_vocals=separate_vocals,
                reuse_cache=reuse_cache,
            )
        finally:
            for p in (in_path, out_path):
                try:
                    p.unlink(missing_ok=True)
                except OSError:
                    pass

    def _resolve_cover_request(
        self,
        *,
        model_id: str,
        pitch_shift: int,
        index_rate: float,
        f0_method: str,
    ) -> tuple[dict[str, Any], int, float, str]:
        model = self.get_model(model_id)
        if model is None:
            raise SongCoverError("Selected song cover voice model was not found.")
        pitch = max(-12, min(12, int(pitch_shift)))
        idx_rate = max(0.0, min(1.0, float(index_rate)))
        f0 = (f0_method or model["f0_method"] or "rmvpe").strip().lower()
        if f0 not in VALID_F0_METHODS:
            f0 = "rmvpe"
        return model, pitch, idx_rate, f0

    def convert_chunk(
        self,
        chunk_wav_bytes: bytes,
        *,
        model_id: str,
        pitch_shift: int = 0,
        index_rate: float = 0.5,
        f0_method: str = "",
        separate_vocals: bool = False,
        reuse_cache: bool = True,
    ) -> bytes:
        """Convert one live audio chunk through the selected RVC model without persisting a track."""
        if not chunk_wav_bytes:
            raise SongCoverError("Audio chunk is empty.")
        model, pitch, idx_rate, f0 = self._resolve_cover_request(
            model_id=model_id,
            pitch_shift=pitch_shift,
            index_rate=index_rate,
            f0_method=f0_method,
        )
        return self._convert_audio_bytes(
            "chunk.wav",
            chunk_wav_bytes,
            model=model,
            pitch=pitch,
            idx_rate=idx_rate,
            f0=f0,
            separate_vocals=separate_vocals,
            reuse_cache=reuse_cache,
        )

    def generate_cover(
        self,
        song_filename: str,
        song_bytes: bytes,
        *,
        model_id: str,
        title: str = "",
        pitch_shift: int = 0,
        index_rate: float = 0.5,
        f0_method: str = "",
        separate_vocals: bool = True,
    ) -> dict[str, Any]:
        if not song_bytes:
            raise SongCoverError("Song audio file is empty.")
        if len(song_bytes) > MAX_SONG_INPUT_BYTES:
            raise SongCoverError("Song audio exceeds the 80 MiB limit.")
        model, pitch, idx_rate, f0 = self._resolve_cover_request(
            model_id=model_id,
            pitch_shift=pitch_shift,
            index_rate=index_rate,
            f0_method=f0_method,
        )
        out_bytes = self._convert_audio_bytes(
            song_filename,
            song_bytes,
            model=model,
            pitch=pitch,
            idx_rate=idx_rate,
            f0=f0,
            separate_vocals=separate_vocals,
            reuse_cache=False,
        )
        cover_title = (title or f"{Path(song_filename).stem} ({model['name']} cover)").strip()[:120]
        return self.import_track(
            f"{cover_title}.wav",
            out_bytes,
            title=cover_title,
            model_id=model["id"],
            model_name=model["name"],
            pitch_shift=pitch,
        )

    def _call_ai_rvc_gradio(
        self,
        api_url: str,
        *,
        in_path: Path,
        song_filename: str,
        song_bytes: bytes,
        model: dict[str, Any],
        pitch: int,
        index_rate: float,
        f0_method: str,
        separate_vocals: bool,
    ) -> bytes:
        """Invoke mason369/AI-RVC Gradio server (optional gradio_client, raw Gradio upload+predict, or /api/cover)."""
        base = api_url.rstrip("/")
        # 1. Try optional gradio_client if installed in the environment
        try:
            from gradio_client import Client, handle_file

            client = Client(base, verbose=False)
            api_info = client.view_api(return_format="dict") or {}
            named = api_info.get("named_endpoints") or {}
            target_ep = next(
                (
                    ep
                    for ep in named
                    if any(k in ep.lower() for k in ("cover", "infer", "convert", "one_click", "predict"))
                ),
                next(iter(named), None),
            )
            if target_ep:
                result = client.predict(
                    handle_file(str(in_path)),
                    model["name"],
                    pitch,
                    index_rate,
                    f0_method,
                    api_name=target_ep,
                )
                candidates = result if isinstance(result, (list, tuple)) else [result]
                for item in candidates:
                    if isinstance(item, str) and Path(item).is_file():
                        return Path(item).read_bytes()
                    if isinstance(item, dict) and isinstance(item.get("path"), str) and Path(item["path"]).is_file():
                        return Path(item["path"]).read_bytes()
        except ImportError:
            pass
        except Exception as exc:
            raise SongCoverError(f"AI-RVC Gradio call failed at {base}: {exc}") from exc

        # 2. Direct Gradio HTTP upload + JSON /api/cover or discovered dependency fallback
        info = ping_ai_rvc(base)
        if not info.get("reachable"):
            raise SongCoverError(str(info.get("error") or f"Could not reach mason369/AI-RVC at {base}."))
        if info.get("gradio"):
            boundary = f"----SillyCompanion{uuid.uuid4().hex}"
            safe_up = _safe_filename(song_filename)
            body = (
                f"--{boundary}\r\n"
                f'Content-Disposition: form-data; name="files"; filename="{safe_up}"\r\n'
                "Content-Type: application/octet-stream\r\n\r\n"
            ).encode("utf-8") + song_bytes + f"\r\n--{boundary}--\r\n".encode("utf-8")
            opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
            uploaded_path = ""
            for up_ep in (f"{base}/gradio_api/upload", f"{base}/upload"):
                try:
                    req = urllib.request.Request(
                        up_ep,
                        data=body,
                        headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
                        method="POST",
                    )
                    with opener.open(req, timeout=120) as resp:
                        paths = json.loads(resp.read().decode("utf-8"))
                        if isinstance(paths, list) and paths:
                            uploaded_path = str(paths[0])
                            break
                except Exception:
                    continue
            ep_list = info.get("endpoints") or []
            cover_ep = next(
                (ep for ep in ep_list if any(k in ep.lower() for k in ("cover", "infer", "convert", "one_click"))),
                None,
            )
            if uploaded_path and cover_ep:
                ep_name = cover_ep.lstrip("/")
                call_url = f"{base}/gradio_api/call/{ep_name}"
                payload = json.dumps(
                    {
                        "data": [
                            {"path": uploaded_path, "meta": {"_type": "gradio.FileData"}},
                            model["name"],
                            pitch,
                            index_rate,
                            f0_method,
                            bool(separate_vocals),
                        ]
                    }
                ).encode("utf-8")
                try:
                    req = urllib.request.Request(
                        call_url,
                        data=payload,
                        headers={"Content-Type": "application/json"},
                        method="POST",
                    )
                    with opener.open(req, timeout=60) as resp:
                        ev = json.loads(resp.read().decode("utf-8"))
                    event_id = str(ev.get("event_id") or "")
                    if event_id:
                        with opener.open(f"{call_url}/{event_id}", timeout=600) as sse:
                            raw_sse = sse.read().decode("utf-8", errors="ignore")
                        for line in raw_sse.splitlines():
                            if not line.startswith("data:"):
                                continue
                            data_val = json.loads(line[5:].strip())
                            items = data_val if isinstance(data_val, list) else [data_val]
                            for it in items:
                                rel_url = it.get("url") if isinstance(it, dict) else None
                                rel_path = it.get("path") if isinstance(it, dict) else None
                                dl_url = rel_url or (f"{base}/gradio_api/file={rel_path}" if rel_path else "")
                                if dl_url:
                                    with opener.open(dl_url, timeout=120) as audio_resp:
                                        return audio_resp.read()
                except Exception:
                    pass

        # 3. Fallback to /api/cover REST endpoint (if using custom wrapper or bridge)
        return self._call_cover_api(
            base,
            song_filename=song_filename,
            song_bytes=song_bytes,
            model=model,
            pitch=pitch,
            index_rate=index_rate,
            f0_method=f0_method,
            separate_vocals=separate_vocals,
        )

    def _call_cover_api(
        self,
        api_url: str,
        *,
        song_filename: str,
        song_bytes: bytes,
        model: dict[str, Any],
        pitch: int,
        index_rate: float,
        f0_method: str,
        separate_vocals: bool,
    ) -> bytes:
        endpoint = f"{api_url.rstrip('/')}/api/cover"
        payload = json.dumps(
            {
                "filename": Path(song_filename).name,
                "audio_base64": base64.b64encode(song_bytes).decode("ascii"),
                "model": model["name"],
                "model_path": model.get("model_path", ""),
                "index_path": model.get("index_path", ""),
                "pitch_shift": pitch,
                "index_rate": index_rate,
                "f0_method": f0_method,
                "separate_vocals": bool(separate_vocals),
            }
        ).encode("utf-8")
        req = urllib.request.Request(
            endpoint,
            data=payload,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        try:
            with opener.open(req, timeout=600) as resp:
                raw_resp = resp.read()
                ctype = str(resp.headers.get("Content-Type") or "").lower()
        except urllib.error.HTTPError as exc:
            raise SongCoverError(f"Song cover API returned HTTP {exc.code}.") from exc
        except Exception as exc:
            raise SongCoverError(f"Could not reach song cover API at {endpoint}: {exc}") from exc

        if "application/json" in ctype or raw_resp.lstrip().startswith(b"{"):
            try:
                parsed = json.loads(raw_resp.decode("utf-8"))
                b64 = parsed.get("audio_base64") or parsed.get("audio")
                if isinstance(b64, str) and b64:
                    return base64.b64decode(b64)
            except Exception as exc:
                raise SongCoverError(f"Invalid JSON audio payload from cover API: {exc}") from exc
            raise SongCoverError("Song cover API response contained no audio_base64 field.")
        if not raw_resp:
            raise SongCoverError("Song cover API returned an empty audio response.")
        return raw_resp

    def _run_local_rvc_python(
        self,
        in_path: Path,
        out_path: Path,
        *,
        model: dict[str, Any],
        pitch: int,
        index_rate: float,
        f0_method: str,
        separate_vocals: bool,
        reuse_cache: bool = False,
    ) -> bytes:
        model_path = model.get("model_path") or ""
        index_path = model.get("index_path") or ""
        if not model_path:
            raise SongCoverError("This voice model has no local .pth path, API URL, or CLI command configured.")
        try:
            RVCInference = _import_rvc_inference()
        except ImportError as exc:
            raise SongCoverError(
                "Local RVC runtime ('rvc-python') is not installed in the sidecar environment. "
                "Either set an Applio/RVC API URL (local or Kaggle tunnel), configure a CLI command template "
                "on the model, or use 'Import Track' for instant Pet Karaoke lip-sync."
            ) from exc

        device = "cpu"
        rvc_version = "v2"
        cached_hit = (
            reuse_cache
            and self._rvc_cache is not None
            and self._rvc_cache[0] == model_path
            and self._rvc_cache[1] == index_path
        )
        try:
            import torch

            if torch.cuda.is_available():
                device = "cuda:0"
            if not cached_hit:
                try:
                    cpt = torch.load(model_path, map_location="cpu", weights_only=False)
                    if isinstance(cpt, dict) and str(cpt.get("version") or "").lower() in ("v1", "v2"):
                        rvc_version = str(cpt["version"]).lower()
                except Exception:
                    pass
        except Exception:
            device = "cpu"

        rvc_f0 = f0_method if f0_method in ("rmvpe", "harvest", "crepe", "pm") else (
            "rmvpe" if device.startswith("cuda") else "pm"
        )

        # Patch rvc_python audio loader to avoid PyAV audio2 incompatibility on Windows
        try:
            import librosa
            import numpy as np
            import soundfile as sf
            import rvc_python.modules.vc.modules as _rvc_vc_mod

            if not getattr(_rvc_vc_mod, "_phoebe_audio_patched", False):
                _orig_load = getattr(_rvc_vc_mod, "load_audio", None)

                def _safe_load_audio(file: Any, sr: int) -> Any:
                    try:
                        clean = str(file).strip(" \n\"")
                        data, orig_sr = sf.read(clean, dtype="float32", always_2d=False)
                        arr = np.asarray(data, dtype=np.float32)
                        if arr.ndim == 2:
                            arr = arr.mean(axis=1)
                        if int(orig_sr) != int(sr):
                            arr = librosa.resample(arr, orig_sr=int(orig_sr), target_sr=int(sr))
                        return arr.astype(np.float32).reshape(-1)
                    except Exception:
                        if _orig_load is not None:
                            return _orig_load(file, sr)
                        raise

                _rvc_vc_mod.load_audio = _safe_load_audio
                _rvc_vc_mod._phoebe_audio_patched = True
        except Exception:
            pass
        _install_faiss_index_cache()

        infer = None
        if reuse_cache and self._rvc_cache is not None:
            c_model, c_index, c_infer = self._rvc_cache
            if c_model == model_path and c_index == index_path:
                infer = c_infer
        with _fairseq_py311_dataclass_compat():
            if infer is None:
                infer = RVCInference(device=device)
                try:
                    infer.load_model(model_path, version=rvc_version, index_path=index_path or "")
                except TypeError:
                    try:
                        infer.load_model(model_path, index_path=index_path or "")
                    except TypeError:
                        infer.load_model(model_path)
                if reuse_cache:
                    self._rvc_cache = (model_path, index_path, infer)
            if reuse_cache:
                _set_streaming_padding(getattr(getattr(infer, "vc", None), "pipeline", None))
            try:
                infer.set_params(f0up_key=pitch, index_rate=index_rate, f0method=rvc_f0, index_path=index_path or "")
            except TypeError:
                infer.set_params(f0up_key=pitch, index_rate=index_rate, f0method=rvc_f0)

            vc_obj = getattr(infer, "vc", None)
            if vc_obj is not None and hasattr(vc_obj, "vc_single"):
                from scipy.io import wavfile

                wav_opt = vc_obj.vc_single(
                    sid=0,
                    input_audio_path=str(in_path),
                    f0_up_key=pitch,
                    f0_file="",
                    f0_method=rvc_f0,
                    file_index=index_path or "",
                    file_index2="",
                    index_rate=index_rate,
                    filter_radius=getattr(infer, "filter_radius", 3),
                    resample_sr=getattr(infer, "resample_sr", 0),
                    rms_mix_rate=getattr(infer, "rms_mix_rate", 1),
                    protect=getattr(infer, "protect", 0.33),
                )
                if isinstance(wav_opt, tuple):
                    err_lines = [ln.strip() for ln in str(wav_opt[0]).splitlines() if ln.strip()]
                    detail = err_lines[-1] if err_lines else "unknown RVC failure"
                    raise SongCoverError(f"RVC inference failed: {detail[:260]}")
                wavfile.write(str(out_path), int(vc_obj.tgt_sr), wav_opt)
            else:
                infer.infer_file(str(in_path), str(out_path))
        if not out_path.is_file() or out_path.stat().st_size == 0:
            raise SongCoverError("Local RVC inference completed without writing output audio.")
        return out_path.read_bytes()


__all__ = [
    "AI_RVC_REPO_URL",
    "DEFAULT_AI_RVC_URL",
    "MAX_COVER_MODEL_BYTES",
    "MAX_SONG_INPUT_BYTES",
    "SongCoverError",
    "SongCoverStore",
    "VALID_COVER_ENGINES",
    "VALID_F0_METHODS",
    "compute_wav_envelope",
    "detect_cover_engine",
    "parse_cover_command",
    "ping_ai_rvc",
]
