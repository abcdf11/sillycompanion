"""Avatar pack manifest validation and safe local storage for SillyCompanion."""

from __future__ import annotations

import base64
import binascii
import io
import json
import mimetypes
import re
import shutil
import uuid
import zipfile
from pathlib import Path, PurePosixPath
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

MAX_ASSET_BYTES = 32 * 1024 * 1024
MAX_PACK_BYTES = 80 * 1024 * 1024
MAX_PACK_FILES = 500
MAX_CUBISM_CORE_BYTES = 6 * 1024 * 1024
BUILTIN_PACK_ID = "default-layered"
RUNTIME_DIR_NAME = "_runtime"
CUBISM_CORE_FILENAME = "live2dcubismcore.min.js"

_SAFE_ID_RE = re.compile(r"[^a-zA-Z0-9_-]+")


class AvatarPackError(ValueError):
    """Raised when an avatar pack manifest or asset upload is invalid."""


class SpriteClipManifest(BaseModel):
    model_config = ConfigDict(extra="ignore")
    frames: list[int] = Field(min_length=1, max_length=256)
    fps: int = Field(default=6, ge=1, le=60)
    loop: bool = True


class AvatarPackManifest(BaseModel):
    model_config = ConfigDict(extra="ignore")
    id: str = Field(default="", max_length=120)
    name: str = Field(min_length=1, max_length=120)
    kind: Literal["layered", "sprite", "live2d", "vrm"]
    author: str = Field(default="", max_length=120)
    scale: float = Field(default=1.0, ge=0.25, le=2.5)
    offset_y: float = Field(default=0.0, ge=-240.0, le=240.0)
    builtin: bool = False
    # Sprite sheet fields
    source: str = Field(default="", max_length=500)
    columns: int = Field(default=1, ge=1, le=64)
    rows: int = Field(default=1, ge=1, le=64)
    animations: dict[str, SpriteClipManifest] = Field(default_factory=dict)
    # Live2D / VRM fields
    model_url: str = Field(default="", max_length=500)
    expressions: dict[str, str] = Field(default_factory=dict)
    motions: dict[str, str] = Field(default_factory=dict)
    mouth_param: str = Field(default="ParamMouthOpenY", max_length=120)
    blink_param: str = Field(default="ParamEyeLOpen", max_length=120)
    camera_distance: float = Field(default=1.65, ge=0.4, le=8.0)
    camera_y: float = Field(default=1.15, ge=-2.0, le=3.0)


DEFAULT_LAYERED_PACK = AvatarPackManifest(
    id=BUILTIN_PACK_ID,
    name="SillyCompanion Layered Rig",
    kind="layered",
    author="SillyCompanion",
    source="/rig",
    builtin=True,
).model_dump()


def safe_pack_id(raw: str) -> str:
    cleaned = _SAFE_ID_RE.sub("-", (raw or "").strip()).strip("-_").lower()
    if not cleaned or cleaned in (".", ".."):
        raise AvatarPackError("Invalid avatar pack ID.")
    if cleaned == BUILTIN_PACK_ID:
        raise AvatarPackError("Cannot overwrite built-in avatar pack.")
    return cleaned[:80]


def safe_asset_path(pack_dir: Path, rel_path: str) -> Path:
    if not rel_path or rel_path.startswith(("/", "\\")) or "\x00" in rel_path:
        raise AvatarPackError("Invalid asset path.")
    base = pack_dir.resolve()
    target = (pack_dir / rel_path).resolve()
    try:
        target.relative_to(base)
    except ValueError as exc:
        raise AvatarPackError("Asset path escapes pack directory.") from exc
    if target == base:
        raise AvatarPackError("Invalid asset file path.")
    return target


def guess_content_type(path: Path) -> str:
    ext = path.suffix.lower()
    if ext == ".png":
        return "image/png"
    if ext == ".webp":
        return "image/webp"
    if ext in (".jpg", ".jpeg"):
        return "image/jpeg"
    if ext in (".vrm", ".glb"):
        return "model/gltf-binary"
    if ext in (".json", ".model3.json"):
        return "application/json"
    if ext == ".moc3":
        return "application/octet-stream"
    if ext == ".js":
        return "application/javascript"
    guessed, _ = mimetypes.guess_type(path.name)
    return guessed or "application/octet-stream"


def _is_junk_entry(parts: tuple[str, ...]) -> bool:
    return any(not part or part in ("__MACOSX", ".DS_Store", "Thumbs.db") or part.startswith("._") for part in parts)


def _normalize_rel_path(raw: str) -> str:
    cleaned = (raw or "").replace("\\", "/").strip().lstrip("/")
    if not cleaned or "\x00" in cleaned:
        raise AvatarPackError("Invalid asset path.")
    parts = tuple(p for p in cleaned.split("/") if p and p != ".")
    if not parts or any(p == ".." for p in parts) or ":" in parts[0]:
        raise AvatarPackError("Invalid asset path.")
    return "/".join(parts)


def _strip_common_root(paths: list[str]) -> dict[str, str]:
    split_paths = [p.split("/") for p in paths]
    if split_paths and all(len(parts) >= 2 for parts in split_paths):
        first = split_paths[0][0]
        if all(parts[0] == first for parts in split_paths):
            return {orig: "/".join(parts[1:]) for orig, parts in zip(paths, split_paths)}
    return {orig: orig for orig in paths}


def _resolve_live2d_ref(pack_dir: Path, model_rel: str, ref_rel: str) -> Path:
    base_dir = PurePosixPath(model_rel).parent
    joined = (base_dir / ref_rel.replace("\\", "/")).as_posix()
    return safe_asset_path(pack_dir, joined)


def _validate_and_find_live2d_model(pack_dir: Path, rel_paths: list[str]) -> str:
    model3_candidates = sorted(
        (p for p in rel_paths if p.lower().endswith(".model3.json")),
        key=lambda p: (p.count("/"), len(p), p.lower()),
    )
    if not model3_candidates:
        if any(p.lower().endswith(".model.json") for p in rel_paths):
            raise AvatarPackError(
                "Found legacy Cubism 2 (.model.json). SillyCompanion requires a Cubism 3/4/5 Live2D model "
                "containing .model3.json and .moc3."
            )
        raise AvatarPackError("No .model3.json file found in the uploaded Live2D archive or folder.")

    chosen = model3_candidates[0]
    chosen_file = safe_asset_path(pack_dir, chosen)
    try:
        model_json = json.loads(chosen_file.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise AvatarPackError(f"Live2D model file '{chosen}' is not valid JSON.") from exc

    if not isinstance(model_json, dict):
        raise AvatarPackError(f"Live2D model file '{chosen}' must be a JSON object.")

    refs = model_json.get("FileReferences")
    if isinstance(refs, dict):
        moc_rel = refs.get("Moc")
        if isinstance(moc_rel, str) and moc_rel.strip():
            moc_path = _resolve_live2d_ref(pack_dir, chosen, moc_rel.strip())
            if not moc_path.is_file():
                raise AvatarPackError(
                    f"Live2D model file '{moc_rel}' referenced by '{chosen}' is missing. "
                    "Upload the full Live2D folder or .zip archive, not just the .model3.json file."
                )
        textures = refs.get("Textures")
        if isinstance(textures, list):
            tex_refs = [t.strip() for t in textures if isinstance(t, str) and t.strip()]
            if tex_refs and not any(_resolve_live2d_ref(pack_dir, chosen, tex).is_file() for tex in tex_refs):
                raise AvatarPackError(
                    f"Live2D texture files referenced by '{chosen}' are missing. "
                    "Upload the full Live2D folder or .zip archive."
                )
    return chosen


class AvatarPackStore:
    """Manages local user avatar packs under ``<data_dir>/avatars/``."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self.root.mkdir(parents=True, exist_ok=True)

    def cubism_core_path(self) -> Path:
        return self.root / RUNTIME_DIR_NAME / CUBISM_CORE_FILENAME

    def has_cubism_core(self) -> bool:
        return self.cubism_core_path().is_file()

    def save_cubism_core(self, raw_bytes: bytes) -> int:
        if len(raw_bytes) < 1024 or len(raw_bytes) > MAX_CUBISM_CORE_BYTES:
            raise AvatarPackError("Cubism Core script size is invalid (expected 1 KiB–6 MiB).")
        if b"Live2DCubismCore" not in raw_bytes and b"csmGetVersion" not in raw_bytes:
            raise AvatarPackError("File does not look like Live2D Cubism Core (live2dcubismcore.min.js).")
        dest = self.cubism_core_path()
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(raw_bytes)
        return len(raw_bytes)

    def read_cubism_core(self) -> bytes:
        path = self.cubism_core_path()
        if not path.is_file():
            raise FileNotFoundError("Cubism Core not installed.")
        return path.read_bytes()

    def list_packs(self) -> list[dict[str, Any]]:
        packs: list[dict[str, Any]] = [dict(DEFAULT_LAYERED_PACK)]
        if not self.root.is_dir():
            return packs
        for child in sorted(self.root.iterdir(), key=lambda p: p.name.lower()):
            if not child.is_dir() or child.name.startswith("_"):
                continue
            manifest_path = child / "manifest.json"
            if not manifest_path.is_file():
                continue
            try:
                data = json.loads(manifest_path.read_text(encoding="utf-8"))
                validated = AvatarPackManifest.model_validate(data).model_dump()
                validated["id"] = child.name
                validated["builtin"] = False
                packs.append(validated)
            except (OSError, json.JSONDecodeError, ValidationError):
                continue
        return packs

    def get_pack(self, pack_id: str) -> dict[str, Any] | None:
        if pack_id == BUILTIN_PACK_ID:
            return dict(DEFAULT_LAYERED_PACK)
        try:
            pid = safe_pack_id(pack_id)
        except AvatarPackError:
            return None
        manifest_path = self.root / pid / "manifest.json"
        if not manifest_path.is_file():
            return None
        try:
            data = json.loads(manifest_path.read_text(encoding="utf-8"))
            validated = AvatarPackManifest.model_validate(data).model_dump()
            validated["id"] = pid
            validated["builtin"] = False
            return validated
        except (OSError, json.JSONDecodeError, ValidationError):
            return None

    def _commit_staged_files(
        self,
        pid: str,
        manifest_raw: dict[str, Any],
        files: list[tuple[str, bytes]],
    ) -> dict[str, Any]:
        if not files:
            raise AvatarPackError("Uploaded avatar folder or archive contains no files.")
        if len(files) > MAX_PACK_FILES:
            raise AvatarPackError(f"Avatar archive exceeds the {MAX_PACK_FILES}-file limit.")
        total_bytes = sum(len(data) for _p, data in files)
        if total_bytes > MAX_PACK_BYTES:
            raise AvatarPackError("Avatar pack exceeds the 80 MiB limit.")

        try:
            manifest = AvatarPackManifest.model_validate({**manifest_raw, "id": pid, "builtin": False})
        except ValidationError as exc:
            raise AvatarPackError(f"Invalid avatar pack manifest: {exc.errors()[0].get('msg')}") from exc

        rel_map = _strip_common_root([rel for rel, _data in files])
        stage_dir = self.root / f"_tmp_{uuid.uuid4().hex}"
        stage_dir.mkdir(parents=True, exist_ok=True)
        try:
            written_paths: list[str] = []
            for raw_rel, content in files:
                rel = rel_map[raw_rel]
                dest = safe_asset_path(stage_dir, rel)
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_bytes(content)
                written_paths.append(rel)

            data = manifest.model_dump()
            if manifest.kind == "live2d":
                data["model_url"] = _validate_and_find_live2d_model(stage_dir, written_paths)
            elif manifest.kind == "vrm":
                vrm_file = next(
                    (p for p in sorted(written_paths) if p.lower().endswith((".vrm", ".glb"))),
                    None,
                )
                if not vrm_file:
                    raise AvatarPackError("No .vrm or .glb file found in uploaded archive.")
                data["model_url"] = vrm_file
            elif manifest.kind == "sprite":
                sprite_file = next(
                    (p for p in sorted(written_paths) if p.lower().endswith((".png", ".webp"))),
                    None,
                )
                if not sprite_file:
                    raise AvatarPackError("No .png or .webp sprite image found in uploaded archive.")
                data["source"] = sprite_file

            final_manifest = AvatarPackManifest.model_validate(data).model_dump()
            final_manifest["id"] = pid
            final_manifest["builtin"] = False
            (stage_dir / "manifest.json").write_text(
                json.dumps(final_manifest, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )

            pack_dir = self.root / pid
            if pack_dir.exists():
                shutil.rmtree(pack_dir)
            stage_dir.rename(pack_dir)
            return final_manifest
        finally:
            if stage_dir.exists():
                shutil.rmtree(stage_dir, ignore_errors=True)

    def save_zip_pack(
        self,
        manifest_raw: dict[str, Any],
        zip_bytes: bytes,
        pack_id: str | None = None,
    ) -> dict[str, Any]:
        if not isinstance(manifest_raw, dict):
            raise AvatarPackError("Manifest must be a JSON object.")
        if len(zip_bytes) > MAX_PACK_BYTES:
            raise AvatarPackError("Avatar archive exceeds the 80 MiB limit.")

        candidate_id = pack_id or str(manifest_raw.get("id") or manifest_raw.get("name") or "")
        pid = safe_pack_id(candidate_id)

        try:
            zf_ctx = zipfile.ZipFile(io.BytesIO(zip_bytes))
        except zipfile.BadZipFile as exc:
            raise AvatarPackError("Uploaded file is not a valid .zip archive.") from exc

        files: list[tuple[str, bytes]] = []
        running_bytes = 0
        with zf_ctx as zf:
            for info in zf.infolist():
                if info.is_dir():
                    continue
                # Reject symlinks stored in ZIP unix mode
                if ((info.external_attr >> 16) & 0o170000) == 0o120000:
                    raise AvatarPackError("Archive contains disallowed symbolic links.")
                raw_name = (info.filename or "").replace("\\", "/")
                raw_parts = tuple(p for p in raw_name.split("/") if p)
                if _is_junk_entry(raw_parts):
                    continue
                norm = _normalize_rel_path(raw_name)
                if len(files) >= MAX_PACK_FILES:
                    raise AvatarPackError(f"Avatar archive exceeds the {MAX_PACK_FILES}-file limit.")
                if running_bytes + info.file_size > MAX_PACK_BYTES:
                    raise AvatarPackError("Avatar archive exceeds the 80 MiB limit.")
                content = zf.read(info)
                running_bytes += len(content)
                if running_bytes > MAX_PACK_BYTES:
                    raise AvatarPackError("Avatar archive exceeds the 80 MiB limit.")
                files.append((norm, content))

        if not files:
            raise AvatarPackError("Uploaded .zip archive contains no usable avatar files.")
        return self._commit_staged_files(pid, manifest_raw, files)

    def save_pack(
        self,
        manifest_raw: dict[str, Any],
        pack_id: str | None = None,
        asset_filename: str | None = None,
        asset_base64: str | None = None,
        assets: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        if not isinstance(manifest_raw, dict):
            raise AvatarPackError("Manifest must be a JSON object.")

        candidate_id = pack_id or str(manifest_raw.get("id") or manifest_raw.get("name") or "")
        pid = safe_pack_id(candidate_id)

        if assets:
            decoded_files: list[tuple[str, bytes]] = []
            running_bytes = 0
            for item in assets:
                if not isinstance(item, dict):
                    raise AvatarPackError("Invalid asset entry.")
                raw_path = str(item.get("path") or "")
                raw_b64 = str(item.get("data_base64") or "")
                norm = _normalize_rel_path(raw_path)
                if _is_junk_entry(tuple(norm.split("/"))):
                    continue
                if len(decoded_files) >= MAX_PACK_FILES:
                    raise AvatarPackError(f"Avatar pack exceeds the {MAX_PACK_FILES}-file limit.")
                try:
                    raw_bytes = base64.b64decode(raw_b64, validate=True)
                except (binascii.Error, ValueError) as exc:
                    raise AvatarPackError(f"Asset '{norm}' is not valid base64: {exc}") from exc
                running_bytes += len(raw_bytes)
                if running_bytes > MAX_PACK_BYTES:
                    raise AvatarPackError("Avatar pack exceeds the 80 MiB limit.")
                decoded_files.append((norm, raw_bytes))
            return self._commit_staged_files(pid, manifest_raw, decoded_files)

        if asset_filename and asset_base64 and asset_filename.lower().endswith(".zip"):
            try:
                raw_bytes = base64.b64decode(asset_base64, validate=True)
            except (binascii.Error, ValueError) as exc:
                raise AvatarPackError(f"Archive is not valid base64: {exc}") from exc
            return self.save_zip_pack(manifest_raw, raw_bytes, pack_id=pid)

        existing_manifest = self.get_pack(pid) if pack_id else None
        merged_input = {**(existing_manifest or {}), **manifest_raw, "id": pid, "builtin": False}
        if existing_manifest:
            if not str(manifest_raw.get("model_url") or "").strip() and existing_manifest.get("model_url"):
                merged_input["model_url"] = existing_manifest["model_url"]
            if not str(manifest_raw.get("source") or "").strip() and existing_manifest.get("source"):
                merged_input["source"] = existing_manifest["source"]

        try:
            manifest = AvatarPackManifest.model_validate(merged_input)
        except ValidationError as exc:
            raise AvatarPackError(f"Invalid avatar pack manifest: {exc.errors()[0].get('msg')}") from exc

        pack_dir = self.root / pid
        pack_dir.mkdir(parents=True, exist_ok=True)

        data = manifest.model_dump()

        if asset_filename and asset_base64:
            clean_name = Path(asset_filename).name
            if not clean_name or clean_name in (".", ".."):
                raise AvatarPackError("Invalid asset filename.")
            try:
                raw_bytes = base64.b64decode(asset_base64, validate=True)
            except (binascii.Error, ValueError) as exc:
                raise AvatarPackError(f"Asset is not valid base64: {exc}") from exc
            if len(raw_bytes) > MAX_ASSET_BYTES:
                raise AvatarPackError("Avatar asset exceeds the 32 MiB limit.")
            dest = safe_asset_path(pack_dir, clean_name)
            dest.write_bytes(raw_bytes)
            if manifest.kind == "live2d" and clean_name.lower().endswith(".json"):
                try:
                    parsed = json.loads(raw_bytes.decode("utf-8"))
                except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                    dest.unlink(missing_ok=True)
                    raise AvatarPackError(f"Live2D model file '{clean_name}' is not valid JSON.") from exc
                refs = parsed.get("FileReferences") if isinstance(parsed, dict) else None
                if isinstance(refs, dict) and (refs.get("Moc") or refs.get("Textures")):
                    try:
                        _validate_and_find_live2d_model(pack_dir, [clean_name])
                    except AvatarPackError:
                        dest.unlink(missing_ok=True)
                        raise
            if manifest.kind == "sprite":
                data["source"] = clean_name
            elif manifest.kind in ("live2d", "vrm"):
                data["model_url"] = clean_name

        # Re-validate after setting uploaded asset path
        final_manifest = AvatarPackManifest.model_validate(data).model_dump()
        final_manifest["id"] = pid
        final_manifest["builtin"] = False
        (pack_dir / "manifest.json").write_text(json.dumps(final_manifest, ensure_ascii=False, indent=2), encoding="utf-8")
        return final_manifest

    def delete_pack(self, pack_id: str) -> None:
        if pack_id == BUILTIN_PACK_ID:
            raise AvatarPackError("Built-in avatar pack cannot be deleted.")
        pid = safe_pack_id(pack_id)
        pack_dir = self.root / pid
        if pack_dir.is_dir():
            for p in sorted(pack_dir.rglob("*"), reverse=True):
                if p.is_file() or p.is_symlink():
                    p.unlink()
                elif p.is_dir():
                    p.rmdir()
            pack_dir.rmdir()

    def read_asset(self, pack_id: str, rel_path: str) -> tuple[bytes, str]:
        pid = safe_pack_id(pack_id)
        pack_dir = self.root / pid
        if not pack_dir.is_dir():
            raise FileNotFoundError("Avatar pack not found.")
        target = safe_asset_path(pack_dir, rel_path)
        if not target.is_file():
            raise FileNotFoundError("Avatar asset not found.")
        return target.read_bytes(), guess_content_type(target)


__all__ = [
    "AvatarPackError",
    "AvatarPackManifest",
    "AvatarPackStore",
    "BUILTIN_PACK_ID",
    "CUBISM_CORE_FILENAME",
    "DEFAULT_LAYERED_PACK",
    "MAX_ASSET_BYTES",
    "MAX_CUBISM_CORE_BYTES",
    "MAX_PACK_BYTES",
    "MAX_PACK_FILES",
    "SpriteClipManifest",
    "safe_asset_path",
    "safe_pack_id",
]
