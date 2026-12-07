"""Character Card V1 / V2 / V3 import & export, compatible with SillyTavern.

Behaviour mirrors SillyTavern's ``character-card-parser.js`` and ``endpoints/characters.js``
(public formats only; no SillyTavern source is reused):

* PNG cards keep base64-encoded JSON in ``tEXt`` chunks keyed ``chara`` (V2) and/or
  ``ccv3`` (V3). When reading, ``ccv3`` takes precedence. ``iTXt`` / ``zTXt`` chunks with
  those keywords are accepted too (some editors write them).
* On write, existing ``chara``/``ccv3`` chunks are removed and both a V2 ``chara`` chunk
  and a V3 ``ccv3`` chunk (``spec`` "chara_card_v3", ``spec_version`` "3.0") are inserted
  just before ``IEND``.
* JSON imports accept V2/V3 (``spec`` present), V1 (top-level ``name``) and Pygmalion /
  Gradio exports (``char_name``).
* Everything is normalised to a V2-shaped dict whose ``data`` is authoritative; V1
  top-level fields are mirrored from it, and SillyTavern's extension defaults are filled.
  Unknown fields (including other apps' ``extensions``) are preserved round-trip.
"""

from __future__ import annotations

import base64
import binascii
import copy
import json
import re
import struct
import zlib
from datetime import datetime, timezone
from typing import Any

PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
CARD_KEYWORDS = ("ccv3", "chara")  # precedence order when reading
MAX_CARD_BYTES = 24 * 1024 * 1024
MAX_METADATA_BYTES = 4 * 1024 * 1024

V1_FIELDS = ("name", "description", "personality", "scenario", "first_mes", "mes_example")


class CardError(ValueError):
    """Raised for unreadable or invalid character cards."""


# ---------------------------------------------------------------------------
# PNG chunk handling
# ---------------------------------------------------------------------------
def _iter_chunks(png: bytes) -> list[tuple[bytes, bytes]]:
    if len(png) > MAX_CARD_BYTES:
        raise CardError("Character card exceeds the 24 MiB limit.")
    if not png.startswith(PNG_SIGNATURE):
        raise CardError("Not a PNG file.")
    chunks: list[tuple[bytes, bytes]] = []
    pos = len(PNG_SIGNATURE)
    while pos + 8 <= len(png):
        (length,) = struct.unpack(">I", png[pos : pos + 4])
        ctype = png[pos + 4 : pos + 8]
        data = png[pos + 8 : pos + 8 + length]
        if pos + 12 + length > len(png):
            raise CardError("Truncated PNG chunk.")
        expected_crc = struct.unpack(">I", png[pos + 8 + length : pos + 12 + length])[0]
        if zlib.crc32(ctype + data) & 0xFFFFFFFF != expected_crc:
            raise CardError("PNG chunk checksum mismatch.")
        chunks.append((ctype, data))
        pos += 12 + length
        if ctype == b"IEND":
            break
    if not chunks or chunks[0][0] != b"IHDR" or len(chunks[0][1]) != 13:
        raise CardError("PNG has no valid IHDR chunk.")
    if chunks[-1][0] != b"IEND" or chunks[-1][1]:
        raise CardError("PNG has no IEND chunk.")
    return chunks


def _build_png(chunks: list[tuple[bytes, bytes]]) -> bytes:
    out = bytearray(PNG_SIGNATURE)
    for ctype, data in chunks:
        out += struct.pack(">I", len(data))
        out += ctype
        out += data
        out += struct.pack(">I", zlib.crc32(ctype + data) & 0xFFFFFFFF)
    return bytes(out)


def _decompress_metadata(data: bytes) -> bytes:
    inflater = zlib.decompressobj()
    result = inflater.decompress(data, MAX_METADATA_BYTES + 1)
    if len(result) > MAX_METADATA_BYTES or not inflater.eof:
        raise CardError("Compressed PNG metadata is too large or incomplete.")
    return result


def _decode_text_chunk(ctype: bytes, data: bytes) -> tuple[str, str] | None:
    """Return (keyword, text) for tEXt / zTXt / iTXt chunks."""
    try:
        if ctype == b"tEXt":
            key, _, text = data.partition(b"\x00")
            return key.decode("latin-1"), text.decode("latin-1")
        if ctype == b"zTXt":
            key, _, rest = data.partition(b"\x00")
            if not rest or rest[0] != 0:
                return None
            return key.decode("latin-1"), _decompress_metadata(rest[1:]).decode("latin-1")
        if ctype == b"iTXt":
            key, _, rest = data.partition(b"\x00")
            compressed, _method = rest[0], rest[1]
            rest = rest[2:]
            _lang, _, rest = rest.partition(b"\x00")
            _tkey, _, text = rest.partition(b"\x00")
            if compressed:
                text = _decompress_metadata(text)
            return key.decode("latin-1"), text.decode("utf-8")
    except (zlib.error, UnicodeDecodeError, IndexError):
        return None
    return None


def _encode_text_chunk(keyword: str, text: str) -> tuple[bytes, bytes]:
    return b"tEXt", keyword.encode("latin-1") + b"\x00" + text.encode("latin-1")


def _b64_json(text: str) -> dict[str, Any]:
    raw = text.strip()
    if len(raw) > MAX_METADATA_BYTES * 4 // 3 + 8:
        raise CardError("Character metadata exceeds the 4 MiB limit.")
    try:
        decoded = base64.b64decode(raw + "=" * (-len(raw) % 4), validate=False).decode("utf-8")
    except (binascii.Error, UnicodeDecodeError) as exc:
        raise CardError(f"Card metadata is not valid base64 UTF-8: {exc}") from exc
    try:
        data = json.loads(decoded)
    except json.JSONDecodeError as exc:
        raise CardError(f"Card metadata is not valid JSON: {exc}") from exc
    if not isinstance(data, dict):
        raise CardError("Card metadata is not a JSON object.")
    return data


def read_png_card(png: bytes) -> dict[str, Any]:
    """Raw card JSON from a PNG (``ccv3`` preferred over ``chara``), not yet normalised."""
    found: dict[str, str] = {}
    for ctype, data in _iter_chunks(png):
        if ctype in (b"tEXt", b"zTXt", b"iTXt"):
            decoded = _decode_text_chunk(ctype, data)
            if decoded is None:
                continue
            key = decoded[0].lower()
            if key in CARD_KEYWORDS and key not in found:
                found[key] = decoded[1]
    if not found:
        raise CardError("PNG has no character card metadata (no 'chara' or 'ccv3' chunk).")
    for key in CARD_KEYWORDS:
        if key in found:
            return _b64_json(found[key])
    raise CardError("No character data.")  # pragma: no cover


def write_png_card(png: bytes, card: dict[str, Any]) -> bytes:
    """Embed ``card`` (normalised V2 dict) into ``png`` as ``chara`` (V2) + ``ccv3`` (V3)."""
    chunks = [
        (t, d)
        for (t, d) in _iter_chunks(png)
        if not (
            t in (b"tEXt", b"zTXt", b"iTXt")
            and (_decode_text_chunk(t, d) or ("", ""))[0].lower() in CARD_KEYWORDS
        )
    ]
    v2 = to_v2(card)
    v2_text = base64.b64encode(json.dumps(v2, ensure_ascii=False).encode("utf-8")).decode("ascii")
    v3 = copy.deepcopy(v2)
    v3["spec"] = "chara_card_v3"
    v3["spec_version"] = "3.0"
    v3_text = base64.b64encode(json.dumps(v3, ensure_ascii=False).encode("utf-8")).decode("ascii")
    chunks[-1:-1] = [_encode_text_chunk("chara", v2_text), _encode_text_chunk("ccv3", v3_text)]
    return _build_png(chunks)


# ---------------------------------------------------------------------------
# Normalisation
# ---------------------------------------------------------------------------
def _str(value: Any) -> str:
    return value if isinstance(value, str) else ("" if value is None else str(value))


def _tags(value: Any) -> list[str]:
    if isinstance(value, str):
        return [t.strip() for t in value.split(",") if t.strip()]
    if isinstance(value, list):
        return [str(t).strip() for t in value if str(t).strip()]
    return []


def _greetings(value: Any) -> list[str]:
    if isinstance(value, list):
        return [str(g) for g in value]
    if isinstance(value, str):
        return [value]
    return []


def detect_spec(card: dict[str, Any]) -> int:
    """1, 2 or 3 following SillyTavern's validator order; 0 when unrecognised."""
    spec = card.get("spec")
    if spec == "chara_card_v3" and isinstance(card.get("data"), dict):
        return 3
    if spec == "chara_card_v2" and isinstance(card.get("data"), dict):
        return 2
    if all(field in card for field in V1_FIELDS) or "name" in card:
        return 1
    if "char_name" in card:
        return 1
    return 0


def normalize_card(raw: dict[str, Any]) -> dict[str, Any]:
    """Return a V2-shaped card (``spec`` chara_card_v2 / 2.0) with ST defaults filled.

    The original object is not modified. Extra keys are preserved.
    """
    if not isinstance(raw, dict):
        raise CardError("Card must be a JSON object.")
    card = copy.deepcopy(raw)
    card.pop("json_data", None)

    if isinstance(card.get("data"), dict) and str(card.get("spec", "")).startswith("chara_card_v"):
        data = card["data"]
    elif "char_name" in card:  # Pygmalion / Gradio export
        data = {
            "name": card.get("char_name"),
            "description": card.get("char_persona", ""),
            "personality": "",
            "scenario": card.get("world_scenario", ""),
            "first_mes": card.get("char_greeting", ""),
            "mes_example": card.get("example_dialogue", ""),
            "creator_notes": card.get("creatorcomment") or card.get("creator_notes", ""),
            "tags": card.get("tags", []),
            "creator": card.get("creator", ""),
            "extensions": {"talkativeness": card.get("talkativeness", 0.5)},
        }
        card = {}
    elif "name" in card:  # V1
        notes = card.get("creatorcomment") or card.get("creator_notes") or ""
        data = {
            "name": card.get("name"),
            "description": card.get("description", ""),
            "personality": card.get("personality", ""),
            "scenario": card.get("scenario", ""),
            "first_mes": card.get("first_mes", ""),
            "mes_example": card.get("mes_example", ""),
            "creator_notes": _str(notes).replace("Creator's notes go here.", ""),
            "tags": card.get("tags", []),
            "creator": card.get("creator", ""),
            "extensions": {
                "talkativeness": card.get("talkativeness", 0.5),
                "fav": card.get("fav", False),
            },
        }
    else:
        raise CardError("Unrecognised character card format (no spec/data, name or char_name).")

    name = _str(data.get("name")).strip()
    if not name:
        raise CardError("Character card has no name.")

    ext = data.get("extensions") if isinstance(data.get("extensions"), dict) else {}
    depth = ext.get("depth_prompt") if isinstance(ext.get("depth_prompt"), dict) else {}
    try:
        depth_value = int(depth.get("depth", 4))
    except (TypeError, ValueError):
        depth_value = 4
    fav = ext.get("fav", False)
    ext.update(
        {
            "talkativeness": ext.get("talkativeness", 0.5),
            "fav": fav is True or fav == "true",
            "world": _str(ext.get("world", "")),
            "depth_prompt": {
                "prompt": _str(depth.get("prompt", "")),
                "depth": depth_value,
                "role": depth.get("role") or "system",
            },
        }
    )

    norm_data = dict(data)
    norm_data.update(
        {
            "name": name,
            "description": _str(data.get("description")),
            "personality": _str(data.get("personality")),
            "scenario": _str(data.get("scenario")),
            "first_mes": _str(data.get("first_mes")),
            "mes_example": _str(data.get("mes_example")),
            "creator_notes": _str(data.get("creator_notes")),
            "system_prompt": _str(data.get("system_prompt")),
            "post_history_instructions": _str(data.get("post_history_instructions")),
            "alternate_greetings": _greetings(data.get("alternate_greetings")),
            "tags": _tags(data.get("tags")),
            "creator": _str(data.get("creator")),
            "character_version": _str(data.get("character_version")),
            "extensions": ext,
        }
    )
    book = data.get("character_book")
    if isinstance(book, dict):
        norm_data["character_book"] = _normalize_book(book)
    else:
        norm_data.pop("character_book", None)

    out = {k: v for k, v in card.items() if k not in ("spec", "spec_version", "data")}
    out.update({"spec": "chara_card_v2", "spec_version": "2.0", "data": norm_data})
    # Mirror V2 -> V1 top-level fields like SillyTavern does.
    for field in V1_FIELDS:
        out[field] = norm_data[field]
    out["tags"] = list(norm_data["tags"])
    out["creatorcomment"] = norm_data["creator_notes"]
    out["talkativeness"] = ext["talkativeness"]
    out["fav"] = ext["fav"]
    out.setdefault("avatar", "none")
    out.setdefault("create_date", datetime.now(timezone.utc).isoformat())
    return out


def _normalize_book(book: dict[str, Any]) -> dict[str, Any]:
    entries = []
    for i, e in enumerate(book.get("entries") or []):
        if not isinstance(e, dict):
            continue
        entry = dict(e)
        entry.setdefault("id", i)
        entry["keys"] = [str(k) for k in (e.get("keys") or [])]
        entry["secondary_keys"] = [str(k) for k in (e.get("secondary_keys") or [])]
        entry["content"] = _str(e.get("content"))
        entry.setdefault("comment", "")
        entry["enabled"] = e.get("enabled", True) is not False
        entry["constant"] = bool(e.get("constant", False))
        entry["selective"] = bool(e.get("selective", False))
        entry.setdefault("insertion_order", 100)
        entry.setdefault("position", "before_char")
        entry.setdefault("use_regex", False)
        entry.setdefault("extensions", {})
        entries.append(entry)
    out = dict(book)
    out["entries"] = entries
    out.setdefault("name", "")
    out.setdefault("extensions", {})
    return out


def to_v2(card: dict[str, Any]) -> dict[str, Any]:
    """Serialisable V2 card (already-normalised input is returned as a deep copy)."""
    norm = card if card.get("spec") == "chara_card_v2" and isinstance(card.get("data"), dict) else normalize_card(card)
    return copy.deepcopy(norm)


# ---------------------------------------------------------------------------
# Public entry points
# ---------------------------------------------------------------------------
def parse_card_bytes(filename: str, data: bytes) -> tuple[dict[str, Any], bytes | None]:
    """Parse an uploaded card. Returns (normalised V2 card, avatar PNG bytes or None)."""
    if len(data) > MAX_CARD_BYTES:
        raise CardError("Character card exceeds the 24 MiB limit.")
    lower = filename.lower()
    if data.startswith(PNG_SIGNATURE) or lower.endswith(".png"):
        return normalize_card(read_png_card(data)), data
    if lower.endswith(".json") or data.lstrip()[:1] == b"{":
        if len(data) > MAX_METADATA_BYTES:
            raise CardError("JSON card exceeds the 4 MiB metadata limit.")
        try:
            raw = json.loads(data.decode("utf-8-sig"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise CardError(f"Invalid JSON card: {exc}") from exc
        return normalize_card(raw), None
    raise CardError("Unsupported card file (expected .png or .json).")


def safe_filename(name: str) -> str:
    cleaned = re.sub(r'[\\/:*?"<>|\x00-\x1f]', "_", name).strip(" .")
    return cleaned[:100] or "character"


__all__ = [
    "CardError",
    "read_png_card",
    "write_png_card",
    "normalize_card",
    "to_v2",
    "parse_card_bytes",
    "detect_spec",
    "safe_filename",
]
