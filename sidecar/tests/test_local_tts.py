"""Tests for local TTS model importing, path registration, adapters, and HTTP/WS endpoints."""

from __future__ import annotations

import asyncio
import io
import json
import sys
import types
import uuid
import zipfile
from pathlib import Path
from unittest.mock import patch

import numpy as np
import pytest
from fastapi.testclient import TestClient

from phoebe_sidecar.app import create_app
from phoebe_sidecar.store import Store
from phoebe_sidecar.voice import LocalTtsError, LocalTtsModelStore, detect_tts_engine, synthesize_tts


def _send(ws, type_: str, payload: dict | None = None) -> str:
    frame = {"v": 1, "type": type_, "id": uuid.uuid4().hex, "payload": payload or {}}
    ws.send_json(frame)
    return frame["id"]


def _hello(ws) -> dict:
    _send(ws, "hello", {"client": "studio"})
    assert ws.receive_json()["type"] == "hello.ok"
    snap = ws.receive_json()
    assert snap["type"] == "state.snapshot"
    return snap["payload"]


def _until(ws, type_: str) -> list[dict]:
    frames = []
    for _ in range(30):
        frame = ws.receive_json()
        frames.append(frame)
        if frame["type"] == type_:
            return frames
    raise AssertionError(f"Missing {type_}: {frames}")


def test_detect_tts_engine() -> None:
    assert detect_tts_engine(["en_US-amy-medium.onnx", "en_US-amy-medium.onnx.json"]) == "piper_onnx"
    assert detect_tts_engine(["kokoro-v1.0.onnx", "voices-v1.0.bin"]) == "kokoro_onnx"
    assert detect_tts_engine(["sample_voice.wav"]) == "gpt_sovits_ref"
    with pytest.raises(LocalTtsError):
        detect_tts_engine(["notes.txt"])


def test_import_files_zip_and_register_path(tmp_path: Path) -> None:
    store = LocalTtsModelStore(tmp_path / "tts_models")

    # Multi-file import (append companion .onnx.json)
    m1 = store.import_files([("amy.onnx", b"ONNXBYTES")], name="Amy Voice", engine="auto")
    assert m1["engine"] == "piper_onnx"
    assert m1["model_file"] == "amy.onnx"

    m1_updated = store.import_files(
        [("amy.onnx.json", b'{"audio":{"sample_rate":22050}}')],
        model_id=m1["id"],
        append=True,
    )
    assert m1_updated["config_file"] == "amy.onnx.json"
    resolved = store.resolve_paths(store.get_model(m1["id"]) or {})
    assert resolved["model_path"] is not None and resolved["model_path"].is_file()
    assert resolved["config_path"] is not None and resolved["config_path"].is_file()

    # ZIP import with single wrapper dir stripping
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("kokoro_pack/kokoro.onnx", b"KOKORO")
        zf.writestr("kokoro_pack/voices-v1.0.bin", b"VOICES")
    m2 = store.import_zip(buf.getvalue(), name="Kokoro Local")
    assert m2["engine"] == "kokoro_onnx"
    assert m2["model_file"] == "kokoro.onnx"
    assert m2["voices_file"] == "voices-v1.0.bin"

    # Reject zip-slip traversal
    bad_buf = io.BytesIO()
    with zipfile.ZipFile(bad_buf, "w") as zf:
        zf.writestr("../escape.onnx", b"NOPE")
    with pytest.raises(LocalTtsError):
        store.import_zip(bad_buf.getvalue())

    # Register existing disk path & verify delete keeps external file
    ext_dir = tmp_path / "external_voice"
    ext_dir.mkdir()
    ext_onnx = ext_dir / "custom.onnx"
    ext_json = ext_dir / "custom.onnx.json"
    ext_onnx.write_bytes(b"EXT_ONNX")
    ext_json.write_text('{"audio":{"sample_rate":22050}}', encoding="utf-8")

    linked = store.register_local_path(model_path=str(ext_onnx), name="External Piper")
    assert linked["source"] == "linked"
    assert linked["engine"] == "piper_onnx"
    linked_paths = store.resolve_paths(store.get_model(linked["id"]) or {})
    assert linked_paths["model_path"] == ext_onnx
    assert linked_paths["config_path"] == ext_json

    store.delete_model(linked["id"])
    assert store.get_model(linked["id"]) is None
    assert ext_onnx.is_file()


def test_synthesize_local_piper_kokoro_and_missing_runtime(tmp_path: Path) -> None:
    store = LocalTtsModelStore(tmp_path / "tts_models")
    piper_item = store.import_files(
        [("voice.onnx", b"ONNX"), ("voice.onnx.json", b'{"audio":{"sample_rate":22050}}')],
        name="Test Piper",
        engine="piper_onnx",
    )

    # Fake piper.voice module
    class _FakePiperVoice:
        @classmethod
        def load(cls, model_path: str, config_path: str | None = None):
            assert model_path.endswith("voice.onnx")
            return cls()

        def synthesize_wav(self, text: str, wf) -> None:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(22050)
            wf.writeframes(np.zeros(4410, dtype=np.int16).tobytes())

    fake_piper = types.ModuleType("piper")
    fake_piper_voice = types.ModuleType("piper.voice")
    fake_piper_voice.PiperVoice = _FakePiperVoice  # type: ignore[attr-defined]
    fake_piper.voice = fake_piper_voice  # type: ignore[attr-defined]

    with patch.dict(sys.modules, {"piper": fake_piper, "piper.voice": fake_piper_voice}):
        res = asyncio.run(
            synthesize_tts(
                "Hello there!",
                {"tts_provider": "local", "local_tts_model_id": piper_item["id"]},
                tmp_path / "out",
                local_tts_store=store,
            )
        )
    assert res.provider == "local"
    assert res.audio_path.is_file()
    assert res.duration_sec > 0.1

    # Missing runtime produces actionable error
    kokoro_item = store.import_files(
        [("kokoro.onnx", b"K"), ("voices-v1.0.bin", b"V")],
        name="Test Kokoro",
        engine="kokoro_onnx",
    )
    with patch.dict(sys.modules, {"kokoro_onnx": None}):
        with pytest.raises(RuntimeError, match="kokoro-onnx"):
            asyncio.run(
                synthesize_tts(
                    "Hello there!",
                    {"tts_provider": "local", "local_tts_model_id": kokoro_item["id"]},
                    tmp_path / "out",
                    local_tts_store=store,
                )
            )


def test_http_import_and_ws_register_delete(tmp_path: Path) -> None:
    store = Store(tmp_path / "app.db")
    app = create_app(store, token="test-token")
    client = TestClient(app)

    ext_wav = tmp_path / "ref_voice.wav"
    ext_wav.write_bytes(b"RIFF0000WAVEfmt ")

    try:
        unauth = client.post("/tts-model/import?filename=v.onnx", content=b"ONNX")
        assert unauth.status_code == 401

        r1 = client.post(
            "/tts-model/import?token=test-token&filename=amy.onnx&name=Amy&activate=false",
            content=b"ONNX",
        )
        assert r1.status_code == 200
        mid = r1.json()["model"]["id"]

        r2 = client.post(
            f"/tts-model/import?token=test-token&filename=amy.onnx.json&model_id={mid}&activate=true",
            content=b"{}",
        )
        assert r2.status_code == 200
        assert r2.json()["model"]["config_file"] == "amy.onnx.json"

        with client.websocket_connect("/ws?token=test-token") as ws:
            snap = _hello(ws)
            assert snap["settings"]["tts_provider"] == "local"
            assert snap["settings"]["local_tts_model_id"] == mid
            assert any(m["id"] == mid for m in snap["workbench"]["tts_models"])

            _send(
                ws,
                "tts.register_path",
                {"model_path": str(ext_wav), "name": "My Ref", "prompt_text": "Hello world", "lang": "en"},
            )
            frames = _until(ws, "settings.changed")
            wb = next(f["payload"] for f in frames if f["type"] == "workbench.state")
            linked = next(m for m in wb["tts_models"] if m["name"] == "My Ref")
            assert linked["engine"] == "gpt_sovits_ref"

            _send(ws, "tts.delete", {"model_id": linked["id"]})
            after_frames = _until(ws, "workbench.state")
            wb_after = after_frames[-1]["payload"]
            assert all(m["id"] != linked["id"] for m in wb_after["tts_models"])
    finally:
        store.close()
