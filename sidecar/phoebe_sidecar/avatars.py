"""Avatar pack manifest validation and safe local storage for SillyCompanion."""

from __future__ import annotations

import base64
import binascii
import json
import mimetypes
import re
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

MAX_ASSET_BYTES = 32 * 1024 * 1024
BUILTIN_PACK_ID = "default-layered"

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
    guessed, _ = mimetypes.guess_type(path.name)
    return guessed or "application/octet-stream"


class AvatarPackStore:
    """Manages local user avatar packs under ``<data_dir>/avatars/``."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self.root.mkdir(parents=True, exist_ok=True)

    def list_packs(self) -> list[dict[str, Any]]:
        packs: list[dict[str, Any]] = [dict(DEFAULT_LAYERED_PACK)]
        if not self.root.is_dir():
            return packs
        for child in sorted(self.root.iterdir(), key=lambda p: p.name.lower()):
            if not child.is_dir():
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

    def save_pack(
        self,
        manifest_raw: dict[str, Any],
        pack_id: str | None = None,
        asset_filename: str | None = None,
        asset_base64: str | None = None,
    ) -> dict[str, Any]:
        if not isinstance(manifest_raw, dict):
            raise AvatarPackError("Manifest must be a JSON object.")

        candidate_id = pack_id or str(manifest_raw.get("id") or manifest_raw.get("name") or "")
        pid = safe_pack_id(candidate_id)

        try:
            manifest = AvatarPackManifest.model_validate({**manifest_raw, "id": pid, "builtin": False})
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
    "DEFAULT_LAYERED_PACK",
    "MAX_ASSET_BYTES",
    "SpriteClipManifest",
    "safe_asset_path",
    "safe_pack_id",
]
