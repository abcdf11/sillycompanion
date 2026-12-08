"""Tests for live background RVC sing-along DSP, chunk conversion, and WS lifecycle."""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any
from unittest.mock import patch

import numpy as np
from fastapi.testclient import TestClient

from phoebe_sidecar.app import create_app
from phoebe_sidecar.store import Store
from phoebe_sidecar.voice.sing_along import (
    SingAlongConfig,
    SingAlongSession,
    apply_gain_and_fade,
    decode_audio_to_mono_f32,
    isolate_center_vocals,
    pcm_to_wav_bytes,
)
from phoebe_sidecar.voice.song_cover import SongCoverStore


def test_isolate_center_vocals_preserves_center_and_attenuates_side_and_sub_bass() -> None:
    sr = 44100
    t = np.arange(int(sr * 0.5), dtype=np.float32) / float(sr)
    # Center vocal (440 Hz identical L & R)
    center_vocal = 0.5 * np.sin(2.0 * math.pi * 440.0 * t).astype(np.float32)
    # Side-panned guitar (1100 Hz opposite polarity L vs R)
    side_guitar = 0.5 * np.sin(2.0 * math.pi * 1100.0 * t).astype(np.float32)
    # Center sub-bass kick (40 Hz)
    sub_bass = 0.5 * np.sin(2.0 * math.pi * 40.0 * t).astype(np.float32)

    stereo_mix = np.stack([center_vocal + side_guitar + sub_bass, center_vocal - side_guitar + sub_bass], axis=1)
    isolated = isolate_center_vocals(stereo_mix, sr)

    assert isolated.shape == (len(t),)
    assert np.isfinite(isolated).all()

    # Check FFT magnitudes at 440 Hz (kept), 1100 Hz (cancelled), and 40 Hz (rolled off)
    spec = np.abs(np.fft.rfft(isolated))
    freqs = np.fft.rfftfreq(len(isolated), d=1.0 / sr)
    mag_440 = float(spec[np.argmin(np.abs(freqs - 440.0))])
    mag_1100 = float(spec[np.argmin(np.abs(freqs - 1100.0))])
    mag_40 = float(spec[np.argmin(np.abs(freqs - 40.0))])

    assert mag_440 > 10.0 * mag_1100
    assert mag_440 > 10.0 * mag_40


def test_wav_encode_decode_and_gain_fade_round_trip() -> None:
    sr = 24000
    t = np.arange(int(sr * 0.4), dtype=np.float32) / float(sr)
    tone = 0.4 * np.sin(2.0 * math.pi * 330.0 * t).astype(np.float32)

    wav_bytes = pcm_to_wav_bytes(tone, sr)
    decoded, out_sr = decode_audio_to_mono_f32(wav_bytes)
    assert out_sr == sr
    assert len(decoded) == len(tone)
    assert float(np.max(np.abs(decoded - tone))) < 0.002

    faded = apply_gain_and_fade(decoded, out_sr, gain=0.8, fade_ms=25.0)
    assert abs(float(faded[0])) < 1e-4
    assert abs(float(faded[-1])) < 1e-4
    assert float(np.max(np.abs(faded))) <= 1.0


def test_convert_chunk_skips_track_manifest_and_cleans_temp_files(tmp_path: Path) -> None:
    store = SongCoverStore(tmp_path / "song_covers")
    model = store.register_model(name="Phoebe-RVC", engine="ai_rvc", api_url="http://127.0.0.1:7860")

    chunk_wav = pcm_to_wav_bytes(np.zeros(4410, dtype=np.float32), 44100)
    with patch.object(SongCoverStore, "_call_ai_rvc_gradio", return_value=chunk_wav) as mock_rvc:
        out = store.convert_chunk(chunk_wav, model_id=model["id"], pitch_shift=2, f0_method="fcpe")

    mock_rvc.assert_called_once()
    assert out == chunk_wav
    assert store.list_tracks() == []
    assert list(store.tmp_dir.iterdir()) == []


def test_ws_sing_along_start_and_stop(tmp_path: Path) -> None:
    db = Store(tmp_path / "phoebe.db")
    try:
        app = create_app(db, "test-token")
        hub = app.state.hub
        model = hub.song_covers.register_model(name="Phoebe-RVC", engine="ai_rvc", api_url="http://127.0.0.1:7860")

        def _fake_start(self: SingAlongSession) -> None:
            self._emit_state("listening", clear_error=True)

        with (
            patch.object(SingAlongSession, "start", _fake_start),
            patch.object(SingAlongSession, "running", property(lambda self: self._state != "idle")),
        ):
            client = TestClient(app)
            with client.websocket_connect("/ws?token=test-token") as ws:
                ws.send_text(json.dumps({"v": 1, "type": "hello", "id": "h1", "payload": {"client": "studio", "version": "0.3.2"}}))
                _hello_ok = json.loads(ws.receive_text())
                snap = json.loads(ws.receive_text())
                assert snap["payload"]["workbench"]["sing_along"]["state"] == "idle"

                ws.send_text(
                    json.dumps(
                        {
                            "v": 1,
                            "type": "sing_along.start",
                            "id": "s1",
                            "payload": {
                                "model_id": model["id"],
                                "pitch_shift": 3,
                                "f0_method": "fcpe",
                                "chunk_sec": 3.5,
                            },
                        }
                    )
                )
                # Receive events until our reply to s1
                reply: dict[str, Any] | None = None
                for _ in range(10):
                    ev = json.loads(ws.receive_text())
                    if ev.get("re") == "s1":
                        reply = ev
                        break
                assert reply is not None
                assert reply["type"] == "sing_along.state"
                assert reply["payload"]["model_id"] == model["id"]
                assert reply["payload"]["pitch_shift"] == 3
                assert reply["payload"]["f0_method"] == "fcpe"

                ws.send_text(json.dumps({"v": 1, "type": "sing_along.stop", "id": "s2", "payload": {}}))
                stop_reply: dict[str, Any] | None = None
                for _ in range(10):
                    ev = json.loads(ws.receive_text())
                    if ev.get("re") == "s2":
                        stop_reply = ev
                        break
                assert stop_reply is not None
                assert stop_reply["type"] == "sing_along.state"
                assert stop_reply["payload"]["running"] is False
    finally:
        db.close()


def test_local_rvc_routing_cpu_fallback_and_f0_mapping(tmp_path: Path) -> None:
    import sys
    import types

    store = SongCoverStore(tmp_path / "song_covers")
    pth = tmp_path / "phoebe.pth"
    pth.write_bytes(b"weights")
    idx = tmp_path / "phoebe.index"
    idx.write_bytes(b"index")
    # Even if api_url is set from the default field, rvc_v2 with model_path routes to local rvc-python
    model = store.register_model(
        name="PhoebeLocal",
        engine="rvc_v2",
        model_path=str(pth),
        index_path=str(idx),
        api_url="http://127.0.0.1:7860",
    )

    chunk_wav = pcm_to_wav_bytes(np.zeros(4410, dtype=np.float32), 44100)
    calls: dict[str, Any] = {}

    class _FakeRvc:
        def __init__(self, device: str = "cpu") -> None:
            calls["device"] = device

        def load_model(self, model_path: str) -> None:
            calls["loaded"] = model_path

        def set_params(self, **kw: Any) -> None:
            calls["params"] = kw

        def infer_file(self, in_path: str, out_path: str) -> None:
            Path(out_path).write_bytes(chunk_wav)

    fake_infer_mod = types.ModuleType("rvc_python.infer")
    fake_infer_mod.RVCInference = _FakeRvc  # type: ignore[attr-defined]
    fake_pkg = types.ModuleType("rvc_python")
    fake_torch = types.ModuleType("torch")
    fake_torch.cuda = types.SimpleNamespace(is_available=lambda: False)  # type: ignore[attr-defined]

    with (
        patch.dict(sys.modules, {"rvc_python": fake_pkg, "rvc_python.infer": fake_infer_mod, "torch": fake_torch}),
        patch.object(SongCoverStore, "_call_cover_api", side_effect=AssertionError("should not call HTTP API")),
    ):
        out = store.convert_chunk(chunk_wav, model_id=model["id"], pitch_shift=2, f0_method="fcpe")

    assert out == chunk_wav
    assert calls["device"] == "cpu"
    assert calls["loaded"] == str(pth.resolve())
    assert calls["params"]["f0method"] == "pm"
    assert calls["params"]["f0up_key"] == 2


def test_fairseq_py311_dataclass_compat_restores_stdlib() -> None:
    import dataclasses
    import sys
    import types
    import pytest
    from phoebe_sidecar.voice.song_cover import _fairseq_py311_dataclass_compat

    class _Sub:
        # Unhashable like real fairseq config dataclasses, which is what makes
        # Python 3.11 reject them as mutable defaults.
        __hash__ = None  # type: ignore[assignment]

    stored_nodes: list[tuple[str, Any]] = []

    class _FakeConfigStore:
        def store(self, name: str, node: Any, *args: Any, **kwargs: Any) -> None:
            stored_nodes.append((name, node))

    orig_store = _FakeConfigStore.store
    fake_hydra = types.ModuleType("hydra")
    fake_core = types.ModuleType("hydra.core")
    fake_cs_mod = types.ModuleType("hydra.core.config_store")
    fake_cs_mod.ConfigStore = _FakeConfigStore  # type: ignore[attr-defined]
    fake_core.config_store = fake_cs_mod  # type: ignore[attr-defined]
    fake_hydra.core = fake_core  # type: ignore[attr-defined]

    with patch.dict(
        sys.modules,
        {
            "hydra": fake_hydra,
            "hydra.core": fake_core,
            "hydra.core.config_store": fake_cs_mod,
        },
    ):
        with _fairseq_py311_dataclass_compat():
            ns = {"__module__": "fairseq.dataclass.configs", "__annotations__": {"sub": _Sub}, "sub": _Sub()}
            cls = dataclasses.dataclass(type("FakeFairseqCfg", (), ns))
            assert isinstance(cls().sub, _Sub)
            _FakeConfigStore().store(name="sub", node=dataclasses.MISSING)

        assert _FakeConfigStore.store is orig_store
        assert len(stored_nodes) == 1
        assert stored_nodes[0][0] == "sub"
        assert isinstance(stored_nodes[0][1], _Sub)

    # Stdlib strictness must be restored outside the context manager
    with pytest.raises(ValueError, match="mutable default"):
        ns2 = {"__module__": "fairseq.dataclass.configs", "__annotations__": {"sub": _Sub}, "sub": _Sub()}
        dataclasses.dataclass(type("FakeFairseqCfg2", (), ns2))

