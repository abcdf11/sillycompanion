import base64
import json
import struct
import zlib
from pathlib import Path

import pytest

from phoebe_sidecar.cards import CardError, MAX_METADATA_BYTES, _build_png, _iter_chunks, normalize_card, parse_card_bytes, read_png_card, write_png_card

ASSETS = Path(__file__).parents[1] / "phoebe_sidecar" / "assets"


def test_png_roundtrip_preserves_extensions_and_prefers_v3():
    card = normalize_card({"name": "Phở 🐾", "description": "Hello {{user}}", "custom": {"untouched": True}})
    card["data"]["extensions"]["vendor"] = {"model": "avatar.vrm"}
    png = write_png_card((ASSETS / "default_avatar.png").read_bytes(), card)
    chunks = _iter_chunks(png)
    v2 = next(data for kind, data in chunks if kind == b"tEXt" and data.startswith(b"chara\0"))
    assert json.loads(base64.b64decode(v2.split(b"\0", 1)[1]))["spec"] == "chara_card_v2"
    assert read_png_card(png)["spec"] == "chara_card_v3"
    parsed, avatar = parse_card_bytes("unicode.png", png)
    assert parsed["data"]["name"] == "Phở 🐾"
    assert parsed["data"]["extensions"]["vendor"] == {"model": "avatar.vrm"}
    assert parsed["custom"] == {"untouched": True}
    assert avatar == png
    assert sum(kind == b"tEXt" and data.startswith(b"chara\0") for kind, data in _iter_chunks(write_png_card(png, parsed))) == 1


@pytest.mark.parametrize("chunk_type", [b"tEXt", b"zTXt", b"iTXt"])
def test_all_supported_png_text_encodings(chunk_type):
    chunks = [(t, d) for t, d in _iter_chunks((ASSETS / "default_avatar.png").read_bytes()) if t not in (b"tEXt", b"zTXt", b"iTXt")]
    metadata = base64.b64encode(json.dumps({"name": "Fixture"}).encode())
    payload = b"chara\0" + ({b"tEXt": metadata, b"zTXt": b"\0" + zlib.compress(metadata), b"iTXt": b"\1\0\0\0" + zlib.compress(metadata)}[chunk_type])
    chunks.insert(-1, (chunk_type, payload))
    assert parse_card_bytes("fixture.png", _build_png(chunks))[0]["data"]["name"] == "Fixture"


def test_png_checksum_and_truncated_crc_are_rejected():
    png = write_png_card((ASSETS / "default_avatar.png").read_bytes(), normalize_card({"name": "A"}))
    with pytest.raises(CardError, match="Truncated"):
        read_png_card(png[:-2])
    damaged = bytearray(png)
    damaged[29] ^= 1
    with pytest.raises(CardError, match="checksum"):
        read_png_card(bytes(damaged))


def test_compressed_metadata_bomb_is_bounded():
    chunks = _iter_chunks((ASSETS / "default_avatar.png").read_bytes())
    chunks.insert(-1, (b"zTXt", b"chara\0\0" + zlib.compress(b"A" * (MAX_METADATA_BYTES + 1))))
    with pytest.raises(CardError, match="too large"):
        read_png_card(_build_png(chunks))


def test_json_bom_and_pygmalion_import():
    card, avatar = parse_card_bytes("legacy.json", b'\xef\xbb\xbf{"char_name":"Ada","char_persona":"curious","char_greeting":"Hello"}')
    assert card["data"]["description"] == "curious"
    assert card["data"]["first_mes"] == "Hello"
    assert avatar is None


@pytest.mark.parametrize("data", [b"[]", b"{}", b'{"name":""}', b'{"spec":"chara_card_v2","data":null}'])
def test_invalid_card_objects(data):
    with pytest.raises(CardError):
        parse_card_bytes("invalid.json", data)
