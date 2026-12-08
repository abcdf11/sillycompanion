"""Tests for native full-duplex Speech-to-Speech transport & local S2S model importer (Haru-4B, speech.cpp, Moshi)."""

from __future__ import annotations

import base64
import json
import uuid
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from fastapi.testclient import TestClient

from phoebe_sidecar.app import create_app
from phoebe_sidecar.full_duplex import (
    FullDuplexBrain,
    decode_server_frame,
    encode_client_audio_frame,
    parse_server_command,
    resample_pcm16,
)
from phoebe_sidecar.live_profiles import LiveProfileSave, realtime_url
from phoebe_sidecar.store import Store
from phoebe_sidecar.voice.s2s_models import LocalS2sError, LocalS2sModelStore, detect_s2s_engine


def test_live_profile_validation_for_full_duplex_protocols() -> None:
    prof = LiveProfileSave(
        name="Haru-4B",
        protocol="speech_cpp",
        model="Haru-4B-GGUF",
        voice="default",
        endpoint="ws://127.0.0.1:8080/v1/dialogue",
        model_path="C:/Models/Haru-4B.gguf",
        server_command="speech-server --model {model_path} --port 8080",
        sample_rate=24000,
        frame_ms=133,
        full_duplex=True,
    )
    assert realtime_url(prof.protocol, prof.endpoint, prof.model) == "ws://127.0.0.1:8080/v1/dialogue"
    assert realtime_url("haru", "", "haru-4b") == "ws://127.0.0.1:8998/api/chat"

    with pytest.raises(ValueError):
        LiveProfileSave(
            name="Unsafe Remote",
            protocol="haru",
            model="haru-4b",
            voice="default",
            endpoint="ws://192.168.1.50:8998/api/chat",
        )

    with pytest.raises(ValueError):
        LiveProfileSave(
            name="Shell Injection",
            protocol="speech_cpp",
            model="haru-4b",
            voice="default",
            server_command="speech-server && whoami",
        )


def test_local_s2s_model_store_detection_and_lifecycle(tmp_path: Path) -> None:
    gguf_file = tmp_path / "Haru-4B-Q8_0.gguf"
    gguf_file.write_bytes(b"GGUF-mock")
    ref_wav = tmp_path / "phoebe_ref.wav"
    ref_wav.write_bytes(b"RIFFmock")

    hf_dir = tmp_path / "Haru-4B-HF"
    hf_dir.mkdir()
    (hf_dir / "config.json").write_text("{}", encoding="utf-8")

    moshi_file = tmp_path / "personaplex-moshi.gguf"
    moshi_file.write_bytes(b"GGUF-moshi")

    assert detect_s2s_engine(str(gguf_file)) == "haru_gguf"
    assert detect_s2s_engine(str(hf_dir)) == "haru_hf"
    assert detect_s2s_engine(str(moshi_file)) == "moshi_local"

    s2s_store = LocalS2sModelStore(tmp_path / "s2s_store")
    saved = s2s_store.register_model(
        model_path=str(gguf_file),
        ref_audio_path=str(ref_wav),
        server_command="speech-server --model {model_path} --port 8080",
        sample_rate=24000,
        frame_ms=133,
        full_duplex=True,
    )
    assert saved["engine"] == "haru_gguf"
    assert saved["protocol"] == "speech_cpp"
    assert saved["endpoint"] == "ws://127.0.0.1:8080/v1/dialogue"
    assert saved["ref_audio_path"] == str(ref_wav.resolve())
    assert len(s2s_store.list_models()) == 1

    with pytest.raises(LocalS2sError):
        s2s_store.register_model(model_path=str(tmp_path / "missing.gguf"))

    with pytest.raises(LocalS2sError):
        s2s_store.register_model(model_path=str(gguf_file), server_command="speech-server | calc.exe")

    assert s2s_store.delete_model(saved["id"]) is True
    assert s2s_store.list_models() == []


def test_full_duplex_audio_framing_and_controls(tmp_path: Path) -> None:
    # 133 ms at 16 kHz = ~2128 samples -> resampled to 24 kHz = ~3192 samples (Haru frame cadence)
    in_samples = np.full(2133, 500, dtype="<i2").tobytes()
    out_24k = resample_pcm16(in_samples, 16000, 24000)
    assert abs((len(out_24k) // 2) - 3200) <= 2

    # Wire framing for haru/speech_cpp vs moshi
    assert encode_client_audio_frame("haru", b"\x01\x02\x03\x04") == b"\x01\x02\x03\x04"
    assert encode_client_audio_frame("moshi", b"\x01\x02\x03\x04") == b"\x01\x01\x02\x03\x04"

    assert decode_server_frame("moshi", b"\x01\x10\x20") == ("audio", b"\x10\x20")
    assert decode_server_frame("moshi", b"\x02hello") == ("text", "hello")
    assert decode_server_frame("haru", b"\x10\x20") == ("audio", b"\x10\x20")

    f32 = np.array([0.5, -0.5], dtype="<f4").tobytes()
    kind_f32, pcm_f32 = decode_server_frame("haru", f32, audio_format="float32")
    assert kind_f32 == "audio"
    assert len(pcm_f32) == 4

    b64_pcm = base64.b64encode(b"\x01\x00\x02\x00").decode("ascii")
    assert decode_server_frame("speech_cpp", json.dumps({"type": "audio", "audio": b64_pcm})) == (
        "audio",
        b"\x01\x00\x02\x00",
    )
    assert decode_server_frame("speech_cpp", json.dumps({"type": "text", "delta": "hi"})) == ("text", "hi")
    assert decode_server_frame("speech_cpp", json.dumps({"type": "interrupted"}))[0] == "interrupted"
    assert decode_server_frame("speech_cpp", json.dumps({"type": "turn_done"}))[0] == "turn_done"

    # Safe command parsing keeps paths with spaces inside a single argv token
    argv = parse_server_command(
        'speech-server --model "{model_path}" --port 8080',
        model_path=r"C:\My Models\Haru 4B.gguf",
    )
    assert argv == ["speech-server", "--model", r"C:\My Models\Haru 4B.gguf", "--port", "8080"]

    brain = FullDuplexBrain(
        protocol="haru",
        endpoint="",
        model="Haru-4B",
        voice="default",
        api_key="",
        input_device="",
        output_device="",
        instructions="Speak naturally.",
        full_duplex=True,
    )
    assert brain._muted is False
    assert brain._ptt is True
    brain.set_ptt(False)
    assert brain._muted is True
    brain.set_ptt(True)
    assert brain._muted is False
    brain.shutdown()


def test_ws_register_and_delete_s2s_model_creates_live_profile(tmp_path: Path) -> None:
    model_file = tmp_path / "Haru-4B-Q4_K_M.gguf"
    model_file.write_bytes(b"GGUF-test")
    ref_wav = tmp_path / "clone.wav"
    ref_wav.write_bytes(b"RIFFtest")

    store = Store(tmp_path / "ws_s2s.db")
    with TestClient(create_app(store, "test-token")) as client, client.websocket_connect("/ws?token=test-token") as ws:
        def send(kind: str, **payload: Any) -> None:
            ws.send_json({"v": 1, "type": kind, "id": uuid.uuid4().hex, "payload": payload})

        send("hello", client="studio")
        assert ws.receive_json()["type"] == "hello.ok"
        snap = ws.receive_json()["payload"]
        assert snap["workbench"]["s2s_models"] == []

        send(
            "s2s.register",
            name="Haru-4B Test",
            model_path=str(model_file),
            ref_audio_path=str(ref_wav),
            create_live_profile=True,
        )

        changed_settings = None
        wb_state = None
        for _ in range(10):
            ev = ws.receive_json()
            if ev["type"] == "settings.changed":
                changed_settings = ev["payload"]["settings"]
            elif ev["type"] == "workbench.state":
                wb_state = ev["payload"]
            if changed_settings is not None and wb_state is not None:
                break

        assert changed_settings is not None
        assert wb_state is not None
        assert len(wb_state["s2s_models"]) == 1
        assert wb_state["s2s_models"][0]["engine"] == "haru_gguf"
        assert changed_settings["live_profiles"][-1]["protocol"] == "speech_cpp"
        assert changed_settings["live_profile_id"] == changed_settings["live_profiles"][-1]["id"]

        send("s2s.delete", model_id=wb_state["s2s_models"][0]["id"])
        wb_after = ws.receive_json()
        assert wb_after["type"] == "workbench.state"
        assert wb_after["payload"]["s2s_models"] == []

    store.close()
