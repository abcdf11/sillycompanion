"""Tests for the low-delay streaming sing-along pipeline (crossfade, output ring, echo cancel)."""

from __future__ import annotations

import math

import numpy as np

from phoebe_sidecar.voice.sing_along import (
    EchoCanceller,
    OutputRing,
    StreamingConverter,
    resample_audio,
)

SR = 44100


def _identity(mono: np.ndarray, sr: int) -> tuple[np.ndarray, int]:
    return mono.copy(), sr


def _stereo_tone(n: int, start: int, freq: float = 330.0, amp: float = 0.3) -> np.ndarray:
    t = (np.arange(start, start + n, dtype=np.float64)) / SR
    tone = (amp * np.sin(2.0 * math.pi * freq * t)).astype(np.float32)
    return np.stack([tone, tone], axis=1)


def test_streaming_identity_output_is_continuous_and_delayed_by_crossfade() -> None:
    conv = StreamingConverter(_identity, sample_rate=SR, context_sec=0.5, crossfade_ms=20.0,
                              isolate_vocals=False, vocal_gain=1.0, gate_rms=0.0)
    # Make tanh nearly linear for the check.
    conv.gain = 1.0
    block = int(SR * 0.1)
    outs = []
    pos = 0
    for _ in range(12):
        vocal, music, _center = conv.process(_stereo_tone(block, pos, amp=0.05))
        assert vocal.shape == (block,)
        assert music.shape == (block, 2)
        outs.append(vocal)
        pos += block
    out = np.concatenate(outs)
    x = conv.xfade
    expected = np.tanh(_stereo_tone(pos, 0, amp=0.05)[:, 0])
    # After the first block, output equals the input timeline delayed by the crossfade.
    steady = out[block:]
    ref = expected[block - x: pos - x]
    assert float(np.max(np.abs(steady - ref))) < 1e-3
    # No clicks: the sample-to-sample jump never exceeds the tone's own slope.
    max_step = 0.05 * 2 * math.pi * 330.0 / SR * 1.2
    assert float(np.max(np.abs(np.diff(steady)))) < max_step


def test_streaming_handles_resampled_model_output_and_variable_blocks() -> None:
    def to_40k(mono: np.ndarray, sr: int) -> tuple[np.ndarray, int]:
        return resample_audio(mono, sr, 40000), 40000

    conv = StreamingConverter(to_40k, sample_rate=SR, context_sec=0.5, crossfade_ms=30.0,
                              isolate_vocals=False, gate_rms=0.0)
    pos = 0
    for n in (11025, 4410, 22050, 2205, 8820):  # catch-up merges give uneven block sizes
        vocal, music, _ = conv.process(_stereo_tone(n, pos, amp=0.2))
        assert vocal.shape == (n,) and music.shape == (n, 2)
        assert np.isfinite(vocal).all()
        pos += n
    assert conv.converted_blocks == 5


def test_streaming_gates_silence_and_mute_without_calling_model() -> None:
    calls = {"n": 0}

    def counting(mono: np.ndarray, sr: int) -> tuple[np.ndarray, int]:
        calls["n"] += 1
        return mono, sr

    conv = StreamingConverter(counting, sample_rate=SR, context_sec=0.25, crossfade_ms=20.0, isolate_vocals=False)
    block = 4410
    vocal, _, _ = conv.process(np.zeros((block, 2), dtype=np.float32))
    assert calls["n"] == 0 and not np.any(vocal)
    vocal, _, _ = conv.process(_stereo_tone(block, 0), mute=True)
    assert calls["n"] == 0 and not np.any(vocal)
    vocal, _, _ = conv.process(_stereo_tone(block, block))
    assert calls["n"] == 1 and np.any(vocal)
    # Going silent fades the held tail out instead of cutting it.
    vocal, _, _ = conv.process(np.zeros((block, 2), dtype=np.float32))
    assert np.any(vocal[: conv.xfade]) and not np.any(vocal[conv.xfade:])


def test_music_span_is_aligned_with_vocal_span() -> None:
    conv = StreamingConverter(_identity, sample_rate=SR, context_sec=0.5, crossfade_ms=20.0,
                              isolate_vocals=False, vocal_gain=1.0, gate_rms=0.0)
    block = 4410
    pos = 0
    vocals, musics = [], []
    for _ in range(6):
        sig = _stereo_tone(block, pos, amp=0.03)
        v, m, _ = conv.process(sig)
        vocals.append(v)
        musics.append(m[:, 0])
        pos += block
    v = np.concatenate(vocals)[block:]
    m = np.concatenate(musics)[block:]
    assert float(np.max(np.abs(v - np.tanh(m)))) < 1e-3


def test_output_ring_primes_underruns_and_caps_backlog() -> None:
    ring = OutputRing(1000, prefill_sec=0.05, max_sec=0.2)
    assert not np.any(ring.read(10))  # not primed yet
    ring.write(np.ones((60, 3), dtype=np.float32))
    out = ring.read(40)
    assert np.all(out == 1.0)
    out = ring.read(40)  # only 20 left -> underrun, rest silence
    assert np.all(out[:20] == 1.0) and not np.any(out[20:])
    assert ring.underruns == 1
    ring.write(np.ones((500, 3), dtype=np.float32))
    assert ring.level_frames <= ring.max_frames
    assert ring.dropped_frames > 0


def test_echo_canceller_finds_delay_and_removes_own_voice() -> None:
    rng = np.random.default_rng(7)
    ec = EchoCanceller(SR, history_sec=3.0, max_lag_sec=1.0)
    total = SR * 2
    voice = (0.2 * rng.standard_normal(total)).astype(np.float32)
    lag = int(SR * 0.23)
    gain = 0.6
    music = (0.05 * rng.standard_normal((total, 2))).astype(np.float32)

    block = int(SR * 0.25)
    played = 0
    captured = 0
    reductions = []
    while captured + block <= total:
        # Output callback plays the next block of her voice.
        ec.record_played(voice[played: played + block])
        played += block
        # Loopback hears music plus her voice from `lag` samples ago.
        idx = np.arange(captured, captured + block) - lag
        echo = np.where(idx >= 0, voice[np.clip(idx, 0, None)], 0.0).astype(np.float32) * gain
        cap = music[captured: captured + block] + echo[:, None]
        captured += block
        cleaned = ec.process(cap, captured)
        if ec.locked:
            residual = cleaned - music[captured - block: captured]
            reductions.append(float(np.sum(residual ** 2)) / float(np.sum(echo ** 2) * 2 + 1e-9))
    assert ec.locked
    assert ec.offset == lag
    assert reductions and max(reductions[-3:]) < 0.01  # > 20 dB of echo removed


def test_resample_audio_length_and_stereo() -> None:
    mono = np.zeros(40000, dtype=np.float32)
    assert resample_audio(mono, 40000, SR).shape[0] == SR
    st = np.zeros((48000, 2), dtype=np.float32)
    assert resample_audio(st, 48000, SR).shape == (SR, 2)


def test_streaming_padding_and_faiss_index_cache(tmp_path) -> None:
    import types

    from phoebe_sidecar.voice.song_cover import _CachedFaiss, _set_streaming_padding

    pipe = types.SimpleNamespace(sr=16000, x_pad=3, t_pad=48000, t_pad2=96000, t_pad_tgt=40000 * 3)
    _set_streaming_padding(pipe, 0.5)
    assert (pipe.t_pad, pipe.t_pad2, pipe.t_pad_tgt) == (8000, 16000, 20000)

    reads = {"n": 0, "recon": 0}

    class _Idx:
        ntotal = 4

        def reconstruct_n(self, start: int, n: int) -> list[int]:
            reads["recon"] += 1
            return [start, n]

    class _RealFaiss:
        METRIC = "x"

        def read_index(self, path: str) -> _Idx:
            reads["n"] += 1
            return _Idx()

    idx_file = tmp_path / "v.index"
    idx_file.write_bytes(b"x")
    cf = _CachedFaiss(_RealFaiss())
    a = cf.read_index(str(idx_file))
    b = cf.read_index(str(idx_file))
    a.reconstruct_n(0, a.ntotal)
    b.reconstruct_n(0, b.ntotal)
    assert reads == {"n": 1, "recon": 1}
    assert cf.METRIC == "x"
