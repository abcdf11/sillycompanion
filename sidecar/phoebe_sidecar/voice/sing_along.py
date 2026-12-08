"""Low-delay background music listener + streaming RVC sing-along engine.

Captures system speaker playback via Windows WASAPI loopback (``soundcard``),
attenuates stereo instruments with a center-channel + vocal bandpass filter,
and streams short blocks through any registered RVC voice model. Each block is
converted with left context and crossfaded into one persistent output stream,
so her voice follows the song a few hundred milliseconds behind instead of a
whole chunk behind. Her own voice is removed from the loopback capture by an
echo canceller, and optional music passthrough replays the song delayed by the
same amount so both stay in sync.
"""

from __future__ import annotations

import io
import logging
import queue
import threading
import time
import wave
from dataclasses import dataclass
from typing import Any, Callable

import numpy as np

from .devices import parse_device_spec, resolve_audio_device
from .song_cover import SongCoverStore

logger = logging.getLogger("phoebe.sidecar.sing_along")

DEFAULT_SAMPLE_RATE = 44100
DEFAULT_BLOCK_SEC = 0.2
DEFAULT_CONTEXT_SEC = 0.5
DEFAULT_CROSSFADE_MS = 60.0
ACTIVE_AUDIO_RMS = 0.002


def isolate_center_vocals(audio_f32: np.ndarray, sample_rate: int = DEFAULT_SAMPLE_RATE) -> np.ndarray:
    """Extract center-panned vocals and attenuate stereo instruments / sub-bass / hiss."""
    arr = np.asarray(audio_f32, dtype=np.float32)
    if arr.size == 0:
        return np.zeros(0, dtype=np.float32)

    is_stereo = arr.ndim == 2 and arr.shape[1] >= 2
    if arr.ndim == 2 and arr.shape[1] == 1:
        arr = arr[:, 0]
        is_stereo = False

    n_samples = int(arr.shape[0])
    n_fft = 2048
    hop = 512
    if n_samples < n_fft:
        mono = 0.5 * (arr[:, 0] + arr[:, 1]) if is_stereo else arr
        return np.clip(mono, -1.0, 1.0).astype(np.float32)

    win = np.hanning(n_fft).astype(np.float32)
    freqs = np.fft.rfftfreq(n_fft, d=1.0 / float(max(8000, sample_rate)))
    bp = np.ones_like(freqs, dtype=np.float32)
    # Gentle roll-off below ~110 Hz (kick/bass) and above ~7.5 kHz (cymbals/air)
    low_bins = freqs < 110.0
    bp[low_bins] = np.clip((freqs[low_bins] - 55.0) / 55.0, 0.0, 1.0)
    high_bins = freqs > 7500.0
    bp[high_bins] = np.clip(1.0 - (freqs[high_bins] - 7500.0) / 3500.0, 0.0, 1.0)

    def _stft(sig: np.ndarray) -> np.ndarray:
        frames = (len(sig) - n_fft) // hop + 1
        out = np.empty((frames, n_fft // 2 + 1), dtype=np.complex64)
        for i in range(frames):
            start = i * hop
            out[i] = np.fft.rfft(sig[start : start + n_fft] * win)
        return out

    if is_stereo:
        left = arr[:, 0]
        right = arr[:, 1]
        mid = 0.5 * (left + right)
        side = 0.5 * (left - right)
        spec_m = _stft(mid)
        spec_s = _stft(side)
        mag_m = np.abs(spec_m)
        mag_s = np.abs(spec_s)
        mask = np.clip((mag_m - 0.85 * mag_s) / (mag_m + 1e-7), 0.0, 1.0) * bp[None, :]
        filtered = spec_m * mask
    else:
        spec_m = _stft(arr)
        filtered = spec_m * bp[None, :]

    out = np.zeros(n_samples, dtype=np.float32)
    norm = np.zeros(n_samples, dtype=np.float32)
    win_sq = win * win
    for i in range(filtered.shape[0]):
        start = i * hop
        frame = np.fft.irfft(filtered[i], n=n_fft).astype(np.float32)
        out[start : start + n_fft] += frame * win
        norm[start : start + n_fft] += win_sq

    valid = norm > 1e-6
    out[valid] /= norm[valid]
    return np.clip(out, -1.0, 1.0).astype(np.float32)


def pcm_to_wav_bytes(mono_f32: np.ndarray, sample_rate: int = DEFAULT_SAMPLE_RATE) -> bytes:
    """Encode mono float32 (-1..1) samples as 16-bit PCM WAV bytes."""
    clipped = np.clip(np.asarray(mono_f32, dtype=np.float32).reshape(-1), -1.0, 1.0)
    pcm16 = (clipped * 32767.0).astype(np.int16)
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(int(sample_rate))
        wf.writeframes(pcm16.tobytes())
    return buf.getvalue()


def decode_audio_to_mono_f32(audio_bytes: bytes) -> tuple[np.ndarray, int]:
    """Decode WAV/MP3/FLAC/OGG bytes into mono float32 samples and sample rate."""
    if not audio_bytes:
        return np.zeros(0, dtype=np.float32), DEFAULT_SAMPLE_RATE
    if audio_bytes[:4] == b"RIFF" and audio_bytes[8:12] == b"WAVE":
        try:
            with wave.open(io.BytesIO(audio_bytes), "rb") as wf:
                sr = int(wf.getframerate() or DEFAULT_SAMPLE_RATE)
                ch = max(1, int(wf.getnchannels() or 1))
                sw = int(wf.getsampwidth() or 2)
                raw = wf.readframes(wf.getnframes())
            if sw == 2:
                arr = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
            elif sw == 4:
                arr = np.frombuffer(raw, dtype=np.int32).astype(np.float32) / 2147483648.0
            else:
                arr = (np.frombuffer(raw, dtype=np.uint8).astype(np.float32) - 128.0) / 128.0
            if ch > 1:
                arr = arr.reshape(-1, ch).mean(axis=1)
            return np.clip(arr, -1.0, 1.0).astype(np.float32), sr
        except Exception:
            pass

    import av

    chunks: list[np.ndarray] = []
    sr = DEFAULT_SAMPLE_RATE
    with av.open(io.BytesIO(audio_bytes)) as container:
        stream = next((s for s in container.streams if s.type == "audio"), None)
        if stream is None:
            return np.zeros(0, dtype=np.float32), sr
        sr = int(stream.rate or DEFAULT_SAMPLE_RATE)
        resampler = av.AudioResampler(format="fltp", layout="mono", rate=sr)
        for frame in container.decode(stream):
            for res in resampler.resample(frame):
                arr = res.to_ndarray().reshape(-1).astype(np.float32)
                if arr.size:
                    chunks.append(arr)
        for res in resampler.resample(None):
            arr = res.to_ndarray().reshape(-1).astype(np.float32)
            if arr.size:
                chunks.append(arr)
    if not chunks:
        return np.zeros(0, dtype=np.float32), sr
    return np.clip(np.concatenate(chunks), -1.0, 1.0).astype(np.float32), sr


def apply_gain_and_fade(
    mono_f32: np.ndarray,
    sample_rate: int,
    *,
    gain: float = 0.85,
    fade_ms: float = 35.0,
) -> np.ndarray:
    """Scale singing volume with soft limiting and smooth chunk edge fades."""
    arr = np.asarray(mono_f32, dtype=np.float32).reshape(-1).copy()
    if arr.size == 0:
        return arr
    g = max(0.05, min(2.5, float(gain)))
    arr = np.tanh(arr * g).astype(np.float32)
    fade_len = min(arr.size // 3, max(0, int(round(sample_rate * (fade_ms / 1000.0)))))
    if fade_len > 1:
        ramp = np.linspace(0.0, 1.0, fade_len, dtype=np.float32)
        arr[:fade_len] *= ramp
        arr[-fade_len:] *= ramp[::-1]
    return arr


def resample_audio(arr: np.ndarray, src_sr: int, dst_sr: int) -> np.ndarray:
    """Resample mono or (n, ch) float32 audio. Uses polyphase filtering when SciPy exists."""
    a = np.asarray(arr, dtype=np.float32)
    src_sr, dst_sr = int(src_sr), int(dst_sr)
    if src_sr == dst_sr or a.shape[0] == 0:
        return a
    try:
        from math import gcd

        from scipy.signal import resample_poly

        g = gcd(src_sr, dst_sr)
        return resample_poly(a, dst_sr // g, src_sr // g, axis=0).astype(np.float32)
    except Exception:
        n_out = max(1, int(round(a.shape[0] * dst_sr / src_sr)))
        x_old = np.linspace(0.0, 1.0, a.shape[0], endpoint=False, dtype=np.float64)
        x_new = np.linspace(0.0, 1.0, n_out, endpoint=False, dtype=np.float64)
        if a.ndim == 1:
            return np.interp(x_new, x_old, a).astype(np.float32)
        return np.stack([np.interp(x_new, x_old, a[:, c]) for c in range(a.shape[1])], axis=1).astype(np.float32)


class OutputRing:
    """Thread-safe FIFO of output frames for one persistent audio stream.

    Frames have three columns: converted vocal (mono), music left, music right.
    The audio callback never blocks: an underrun returns silence and re-primes,
    and a backlog above ``max_frames`` drops the oldest frames to cap latency.
    """

    COLS = 3

    def __init__(self, sample_rate: int, *, prefill_sec: float = 0.06, max_sec: float = 0.6) -> None:
        self.sample_rate = int(sample_rate)
        self.prefill = max(0, int(round(sample_rate * prefill_sec)))
        self.max_frames = max(self.prefill + 1, int(round(sample_rate * max_sec)))
        self._buf = np.zeros((0, self.COLS), dtype=np.float32)
        self._lock = threading.Lock()
        self._primed = False
        self.underruns = 0
        self.dropped_frames = 0

    def write(self, frames: np.ndarray) -> None:
        f = np.asarray(frames, dtype=np.float32).reshape(-1, self.COLS)
        if f.shape[0] == 0:
            return
        with self._lock:
            self._buf = np.concatenate([self._buf, f], axis=0)
            excess = self._buf.shape[0] - self.max_frames
            if excess > 0:
                # Keep only the newest audio so delay cannot creep upward.
                keep = self.prefill + max(0, self.max_frames - self.prefill) // 2
                drop = self._buf.shape[0] - keep
                self._buf = self._buf[drop:]
                self.dropped_frames += drop

    def read(self, n: int) -> np.ndarray:
        out = np.zeros((int(n), self.COLS), dtype=np.float32)
        with self._lock:
            have = self._buf.shape[0]
            if not self._primed:
                if have < max(self.prefill, 1):
                    return out
                self._primed = True
            take = min(have, int(n))
            out[:take] = self._buf[:take]
            self._buf = self._buf[take:]
            if take < n:
                self.underruns += 1
                self._primed = False
        return out

    @property
    def level_frames(self) -> int:
        with self._lock:
            return int(self._buf.shape[0])


class EchoCanceller:
    """Removes the companion's own singing from the loopback capture.

    WASAPI loopback hears everything sent to the speaker, including her voice, so
    the converter would otherwise re-sing itself. The output callback records the
    exact vocal samples it played; the capture thread finds their delay in the
    captured audio by cross-correlation, locks onto it, and subtracts a
    least-squares-scaled copy. Both counters run on the same device clock, so the
    offset between them stays constant once found.
    """

    def __init__(self, sample_rate: int, *, history_sec: float = 3.0, max_lag_sec: float = 1.2) -> None:
        self.sample_rate = int(sample_rate)
        self._hist = np.zeros(max(1, int(sample_rate * history_sec)), dtype=np.float32)
        self._played = 0  # total vocal samples played
        self._lock = threading.Lock()
        self.max_lag = int(sample_rate * max_lag_sec)
        self.offset: int | None = None  # captured_index - played_index
        self._miss = 0

    def record_played(self, vocal: np.ndarray) -> None:
        v = np.asarray(vocal, dtype=np.float32).reshape(-1)
        n = v.shape[0]
        if n == 0:
            return
        size = self._hist.shape[0]
        with self._lock:
            if n >= size:
                v = v[-size:]
                self._played += n - size
                n = size
            pos = self._played % size
            first = min(n, size - pos)
            self._hist[pos : pos + first] = v[:first]
            if first < n:
                self._hist[: n - first] = v[first:]
            self._played += n

    def reset(self) -> None:
        with self._lock:
            self.offset = None
            self._miss = 0

    def _played_window(self, start: int, end: int) -> np.ndarray | None:
        """Played vocal samples with absolute indices [start, end), or None if unavailable."""
        with self._lock:
            played = self._played
            size = self._hist.shape[0]
            if start < played - size or end > played or start >= end or start < 0:
                return None
            idx = np.arange(start, end) % size
            return self._hist[idx].copy()

    def process(self, captured: np.ndarray, capture_end: int) -> np.ndarray:
        """Subtract her voice from a stereo captured block ending at absolute index ``capture_end``."""
        x = np.asarray(captured, dtype=np.float32)
        n = x.shape[0]
        if n == 0:
            return x
        mono = x.mean(axis=1) if x.ndim == 2 else x
        if float(np.sqrt(np.mean(mono * mono))) < 1e-5:
            return x
        if self.offset is None or self._miss >= 4:
            self._search(mono, capture_end)
        if self.offset is None:
            return x
        start = capture_end - n - self.offset
        ref = self._played_window(start, start + n)
        if ref is None:
            return x
        denom = float(np.dot(ref, ref))
        if denom < 1e-6:
            return x
        out = x.copy()
        before = float(np.dot(mono, mono))
        chans = [out[:, c] for c in range(out.shape[1])] if out.ndim == 2 else [out]
        for ch in chans:
            g = max(0.0, min(2.0, float(np.dot(ch, ref)) / denom))
            ch -= g * ref
        after_mono = out.mean(axis=1) if out.ndim == 2 else out
        after = float(np.dot(after_mono, after_mono))
        # If subtraction stopped helping, the device delay changed: search again.
        self._miss = self._miss + 1 if after > 0.9 * before else 0
        return out

    def _search(self, mono: np.ndarray, capture_end: int) -> None:
        n = mono.shape[0]
        with self._lock:
            played = self._played
        lo = max(0, played - self._hist.shape[0])
        win_end = played
        win_start = max(lo, win_end - (self.max_lag + n))
        ref = self._played_window(win_start, win_end)
        if ref is None or ref.shape[0] < n or float(np.dot(ref, ref)) < 1e-4:
            return
        size = 1
        while size < ref.shape[0] + n:
            size *= 2
        corr = np.fft.irfft(np.fft.rfft(ref, size) * np.conj(np.fft.rfft(mono, size)), size)[: ref.shape[0] - n + 1]
        k = int(np.argmax(corr))
        seg = ref[k : k + n]
        ncc = float(corr[k]) / (float(np.linalg.norm(seg)) * float(np.linalg.norm(mono)) + 1e-9)
        if ncc < 0.3:
            return
        self.offset = (capture_end - n) - (win_start + k)
        self._miss = 0

    @property
    def locked(self) -> bool:
        return self.offset is not None


class StreamingConverter:
    """Converts a continuous stream of captured blocks into gap-free sung audio.

    Every step converts ``context + new block`` so RVC has enough left context,
    keeps only the newest part of the result, and overlap-adds it with the held
    tail of the previous step (equal-power crossfade). Output timing matches the
    input timeline exactly, delayed by the crossfade length, so music emitted for
    the same span stays sample-aligned with her voice.
    """

    def __init__(
        self,
        convert: Callable[[np.ndarray, int], tuple[np.ndarray, int]],
        *,
        sample_rate: int = DEFAULT_SAMPLE_RATE,
        context_sec: float = 1.0,
        crossfade_ms: float = 60.0,
        isolate_vocals: bool = True,
        vocal_gain: float = 0.85,
        gate_rms: float = ACTIVE_AUDIO_RMS,
    ) -> None:
        self._convert = convert
        self.sr = int(sample_rate)
        self.context = max(0, int(round(self.sr * context_sec)))
        self.xfade = max(1, int(round(self.sr * crossfade_ms / 1000.0)))
        self.isolate = bool(isolate_vocals)
        self.gain = max(0.05, min(2.5, float(vocal_gain)))
        self.gate_rms = float(gate_rms)
        self._hist = np.zeros((0, 2), dtype=np.float32)
        self._held: np.ndarray | None = None
        t = np.linspace(0.0, np.pi / 2.0, self.xfade, dtype=np.float32)
        self._fade_in = np.sin(t) ** 2
        self._fade_out = np.cos(t) ** 2
        self.last_convert_ms = 0
        self.converted_blocks = 0

    def reset(self) -> None:
        self._hist = np.zeros((0, 2), dtype=np.float32)
        self._held = None

    def process(self, block: np.ndarray, *, mute: bool = False) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        """Feed one stereo block; return ``(vocal, music, music_center)`` for the same number of samples."""
        b = np.asarray(block, dtype=np.float32)
        if b.ndim == 1:
            b = np.stack([b, b], axis=1)
        n = int(b.shape[0])
        if n == 0:
            empty = np.zeros(0, dtype=np.float32)
            return empty, np.zeros((0, 2), dtype=np.float32), empty
        keep = self.context + n + self.xfade
        self._hist = np.concatenate([self._hist, b], axis=0)[-keep:]
        win = self._hist
        x = self.xfade
        # Music for the emitted span: [t - n - x, t - x)
        music = _tail_span(win, n, x)
        mono = isolate_center_vocals(win, self.sr) if self.isolate else win.mean(axis=1).astype(np.float32)
        center = _tail_span(mono, n, x)
        new_part = mono[-n:]
        silent = mute or float(np.sqrt(np.mean(new_part * new_part))) < self.gate_rms
        if silent:
            vocal = np.zeros(n, dtype=np.float32)
            if self._held is not None:
                vocal[: min(n, x)] = (self._held * self._fade_out)[: min(n, x)]
            self._held = None
            return vocal, music, center

        t0 = time.monotonic()
        conv, conv_sr = self._convert(mono, self.sr)
        self.last_convert_ms = int(round((time.monotonic() - t0) * 1000))
        conv = resample_audio(np.asarray(conv, dtype=np.float32).reshape(-1), conv_sr, self.sr)
        need = n + x
        if conv.shape[0] < need:
            conv = np.concatenate([np.zeros(need - conv.shape[0], dtype=np.float32), conv])
        seg = np.tanh(conv[-need:] * self.gain).astype(np.float32)
        head = seg[:x] * self._fade_in
        if self._held is not None:
            head = head + self._held * self._fade_out
        vocal = np.concatenate([head, seg[x:n]])[:n] if n >= x else head[:n]
        self._held = seg[n:] if n >= x else None
        self.converted_blocks += 1
        return vocal.astype(np.float32), music, center


def _tail_span(arr: np.ndarray, n: int, x: int) -> np.ndarray:
    """Samples [len - n - x, len - x) of ``arr``, left-padded with zeros when history is short."""
    end = arr.shape[0] - x
    start = end - n
    if start >= 0:
        return arr[start:end].copy()
    pad_shape = (-start,) + arr.shape[1:]
    body = arr[: max(0, end)]
    return np.concatenate([np.zeros(pad_shape, dtype=np.float32), body], axis=0)


@dataclass
class SingAlongConfig:
    model_id: str
    model_name: str = ""
    pitch_shift: int = 0
    index_rate: float = 0.5
    f0_method: str = "fcpe"
    block_sec: float = DEFAULT_BLOCK_SEC
    context_sec: float = DEFAULT_CONTEXT_SEC
    crossfade_ms: float = DEFAULT_CROSSFADE_MS
    isolate_vocals: bool = True
    separate_vocals: bool = False
    echo_safe: bool = True
    vocal_gain: float = 0.85
    music_passthrough: bool = False
    music_gain: float = 1.0
    remove_original_vocals: bool = True
    capture_device: str = ""
    output_device: str = ""
    chunk_sec: float = 0.0  # legacy field from the chunked engine; ignored


class SingAlongError(RuntimeError):
    pass


class SingAlongSession:
    """Continuously listens to PC speaker loopback and sings along through RVC with low delay.

    Three threads run concurrently so nothing waits on anything else:
    capture (loopback, never paused) → worker (streaming conversion) → one
    persistent output stream fed from a small ring buffer.
    """

    def __init__(
        self,
        song_covers: SongCoverStore,
        config: SingAlongConfig,
        *,
        on_state: Callable[[dict[str, Any]], None] | None = None,
        on_speaking: Callable[[bool], None] | None = None,
        is_externally_speaking: Callable[[], bool] = lambda: False,
    ) -> None:
        self._song_covers = song_covers
        self.config = config
        self._on_state = on_state
        self._on_speaking = on_speaking
        self._is_externally_speaking = is_externally_speaking

        self._stop = threading.Event()
        self._voice_active = threading.Event()
        self._queue: queue.Queue[np.ndarray | None] = queue.Queue(maxsize=64)
        self._capture_thread: threading.Thread | None = None
        self._worker_thread: threading.Thread | None = None

        self._lock = threading.Lock()
        self._state = "idle"
        self._chunks_sung = 0
        self._last_latency_ms = 0
        self._error: str | None = None
        self._amplitude = 0.0
        self._viseme = "sil"
        self._ring = OutputRing(DEFAULT_SAMPLE_RATE)
        self._echo = EchoCanceller(DEFAULT_SAMPLE_RATE)
        self._speaking_reported = False
        self._loop_dev_name = ""

    @property
    def running(self) -> bool:
        return (
            not self._stop.is_set()
            and self._capture_thread is not None
            and self._capture_thread.is_alive()
        )

    @property
    def is_singing(self) -> bool:
        return self._voice_active.is_set() and not self._stop.is_set()

    def get_current_viseme(self) -> tuple[float, str]:
        with self._lock:
            return self._amplitude, self._viseme

    def estimated_delay_ms(self) -> int:
        """Delay between the song and her voice: block + conversion + crossfade + output buffer."""
        c = self.config
        buffered = self._ring.level_frames / float(DEFAULT_SAMPLE_RATE)
        with self._lock:
            proc = self._last_latency_ms / 1000.0
        return int(round((c.block_sec + proc + c.crossfade_ms / 1000.0 + buffered) * 1000))

    def view(self) -> dict[str, Any]:
        c = self.config
        delay = self.estimated_delay_ms()
        with self._lock:
            return {
                "running": self.running,
                "state": self._state,
                "model_id": c.model_id,
                "model_name": c.model_name,
                "chunk_sec": float(c.block_sec),
                "block_sec": float(c.block_sec),
                "context_sec": float(c.context_sec),
                "crossfade_ms": float(c.crossfade_ms),
                "pitch_shift": int(c.pitch_shift),
                "index_rate": float(c.index_rate),
                "f0_method": c.f0_method,
                "isolate_vocals": bool(c.isolate_vocals),
                "separate_vocals": bool(c.separate_vocals),
                "echo_safe": bool(c.echo_safe),
                "vocal_gain": float(c.vocal_gain),
                "music_passthrough": bool(c.music_passthrough),
                "music_gain": float(c.music_gain),
                "remove_original_vocals": bool(c.remove_original_vocals),
                "capture_device": c.capture_device,
                "chunks_sung": int(self._chunks_sung),
                "last_latency_ms": int(self._last_latency_ms),
                "estimated_delay_ms": delay if self._state in ("singing", "listening") else 0,
                "underruns": int(self._ring.underruns),
                "echo_locked": self._echo.locked,
                "error": self._error,
            }

    def _emit_state(self, new_state: str, *, error: str | None = None, clear_error: bool = False) -> None:
        with self._lock:
            changed = self._state != new_state or error is not None or (clear_error and self._error)
            self._state = new_state
            if clear_error:
                self._error = None
            elif error is not None:
                self._error = error
        if changed and self._on_state is not None:
            self._on_state(self.view())

    def start(self) -> None:
        if self.running:
            return
        self._stop.clear()
        self._capture_thread = threading.Thread(target=self._capture_loop, name="PhoebeSingCapture", daemon=True)
        self._worker_thread = threading.Thread(target=self._worker_loop, name="PhoebeSingWorker", daemon=True)
        self._capture_thread.start()
        self._worker_thread.start()
        self._emit_state("loading", clear_error=True)

    def stop(self) -> None:
        self._stop.set()
        self._voice_active.clear()
        with self._lock:
            self._amplitude = 0.0
            self._viseme = "sil"
        try:
            self._queue.put_nowait(None)
        except queue.Full:
            pass
        for t in (self._capture_thread, self._worker_thread):
            if t is not None and t.is_alive() and t is not threading.current_thread():
                t.join(timeout=3.0)
        self._song_covers.release_rvc_cache()
        self._set_speaking(False)
        self._emit_state("idle")

    def _set_speaking(self, speaking: bool) -> None:
        if speaking == self._speaking_reported:
            return
        self._speaking_reported = speaking
        if self._on_speaking is not None:
            self._on_speaking(speaking)

    # ── capture ──────────────────────────────────────────────────────────────

    def _resolve_loopback_speaker(self, sc: Any) -> Any:
        spec = (self.config.capture_device or "").strip()
        if spec:
            _, clean_name, _ = parse_device_spec(spec)
            low = (clean_name or spec).lower()
            match = next(
                (s for s in sc.all_speakers() if low in str(getattr(s, "name", "")).lower()),
                None,
            )
            if match is not None:
                return match
        return sc.default_speaker()

    def _capture_loop(self) -> None:
        import warnings

        try:
            import soundcard as sc
        except Exception as exc:
            self._emit_state("error", error=f"PC audio loopback unavailable (soundcard missing): {exc}")
            return

        warnings.filterwarnings("ignore", message="data discontinuity")
        block_frames = max(256, int(round(DEFAULT_SAMPLE_RATE * self.config.block_sec)))

        while not self._stop.is_set():
            try:
                speaker = self._resolve_loopback_speaker(sc)
                self._loop_dev_name = str(getattr(speaker, "name", ""))
                loop_mic = sc.get_microphone(speaker.name, include_loopback=True)
                captured = 0
                self._echo.reset()
                last_device_check = time.monotonic()
                with loop_mic.recorder(samplerate=DEFAULT_SAMPLE_RATE, channels=2, blocksize=1024) as rec:
                    while not self._stop.is_set():
                        arr = np.asarray(rec.record(numframes=block_frames), dtype=np.float32)
                        if arr.ndim == 1:
                            arr = np.stack([arr, arr], axis=1)
                        captured += int(arr.shape[0])
                        if self.config.echo_safe and not self.config.music_passthrough:
                            arr = self._echo.process(arr, captured)
                        try:
                            self._queue.put_nowait(arr)
                        except queue.Full:
                            pass  # worker is far behind; it will catch up on the next blocks
                        now = time.monotonic()
                        if not self.config.capture_device and now - last_device_check > 5.0:
                            last_device_check = now
                            try:
                                if sc.default_speaker().name != speaker.name:
                                    break
                            except Exception:
                                pass
            except Exception as exc:
                logger.warning("Background sing-along capture error: %s", exc)
                self._emit_state("listening", error=f"Audio loopback waiting: {exc}")
                self._stop.wait(2.0)

    # ── output ───────────────────────────────────────────────────────────────

    def _output_callback(self, outdata: np.ndarray, frames: int, _time: Any, _status: Any) -> None:
        f = self._ring.read(frames)
        vocal = f[:, 0]
        if self.config.echo_safe and not self.config.music_passthrough:
            self._echo.record_played(vocal)
        mix = f[:, 1:3] + vocal[:, None]
        np.clip(mix, -1.0, 1.0, out=mix)
        if outdata.shape[1] == 1:
            outdata[:, 0] = mix.mean(axis=1)
        else:
            outdata[:, :2] = mix
            if outdata.shape[1] > 2:
                outdata[:, 2:] = 0.0
        rms = float(np.sqrt(np.mean(vocal * vocal))) if frames else 0.0
        amp = max(0.0, min(1.0, rms * 3.8))
        vis = "sil" if amp < 0.05 else ("oh" if amp > 0.55 else ("aa" if amp > 0.25 else "ih"))
        with self._lock:
            self._amplitude = amp
            self._viseme = vis
        if amp >= 0.05:
            self._voice_active.set()
        else:
            self._voice_active.clear()

    def _open_output(self) -> Any:
        import sounddevice as sd

        dev_idx = (
            resolve_audio_device(sd, self.config.output_device, "output")
            if self.config.output_device.strip()
            else None
        )
        if self.config.music_passthrough:
            self._check_no_feedback(sd, dev_idx)
        stream = sd.OutputStream(
            device=dev_idx,
            samplerate=DEFAULT_SAMPLE_RATE,
            channels=2,
            dtype="float32",
            blocksize=512,
            latency="low",
            callback=self._output_callback,
        )
        stream.start()
        return stream

    def _check_no_feedback(self, sd: Any, dev_idx: int | None) -> None:
        """Passthrough replays the captured music, so capture and output must differ."""
        try:
            idx = dev_idx if dev_idx is not None else sd.default.device[1]
            out_name = str(sd.query_devices(idx)["name"]).lower()
        except Exception:
            out_name = ""
        loop = self._loop_dev_name.lower()
        if not self.config.capture_device.strip() or (
            out_name and loop and (out_name[:24] in loop or loop[:24] in out_name)
        ):
            raise SingAlongError(
                "Music passthrough needs the song on a separate device: play it into a virtual cable "
                "(for example VB-CABLE), pick that cable as the background music speaker, and keep your "
                "real speakers as the output device."
            )

    # ── worker ───────────────────────────────────────────────────────────────

    def _convert(self, mono: np.ndarray, sr: int) -> tuple[np.ndarray, int]:
        out = self._song_covers.convert_chunk(
            pcm_to_wav_bytes(mono, sr),
            model_id=self.config.model_id,
            pitch_shift=self.config.pitch_shift,
            index_rate=self.config.index_rate,
            f0_method=self.config.f0_method,
            separate_vocals=self.config.separate_vocals,
            reuse_cache=True,
        )
        return decode_audio_to_mono_f32(out)

    def _drain_queue(self, first: np.ndarray) -> np.ndarray | None:
        """Merge any blocks that queued up while converting, so the worker catches up without gaps."""
        parts = [first]
        while True:
            try:
                nxt = self._queue.get_nowait()
            except queue.Empty:
                break
            if nxt is None:
                return None
            parts.append(nxt)
        return parts[0] if len(parts) == 1 else np.concatenate(parts, axis=0)

    def _worker_loop(self) -> None:
        c = self.config
        conv = StreamingConverter(
            self._convert,
            sample_rate=DEFAULT_SAMPLE_RATE,
            context_sec=c.context_sec,
            crossfade_ms=c.crossfade_ms,
            isolate_vocals=c.isolate_vocals,
            vocal_gain=c.vocal_gain,
        )
        # Warm up: the first conversion loads the voice model and pitch tracker.
        try:
            t = np.arange(int(DEFAULT_SAMPLE_RATE * 0.5), dtype=np.float32) / DEFAULT_SAMPLE_RATE
            self._convert((0.2 * np.sin(2 * np.pi * 220.0 * t)).astype(np.float32), DEFAULT_SAMPLE_RATE)
        except Exception as exc:
            logger.warning("Sing-along warm-up failed: %s", exc)
            self._emit_state("error", error=f"Voice model failed to load: {str(exc)[:240]}")
            self._stop.set()
            return
        try:
            stream = self._open_output()
        except Exception as exc:
            self._emit_state("error", error=str(exc)[:300])
            self._stop.set()
            return
        # Drop audio captured during warm-up so singing starts in step with the song.
        while True:
            try:
                if self._queue.get_nowait() is None:
                    break
            except queue.Empty:
                break
        self._emit_state("listening", clear_error=True)
        try:
            while not self._stop.is_set():
                try:
                    item = self._queue.get(timeout=0.5)
                except queue.Empty:
                    self._set_speaking(False)
                    continue
                if item is None:
                    break
                block = self._drain_queue(item)
                if block is None or self._stop.is_set():
                    break
                try:
                    vocal, music, center = conv.process(block, mute=self._is_externally_speaking())
                except Exception as exc:
                    logger.warning("Sing-along conversion error: %s", exc)
                    self._emit_state("listening", error=str(exc)[:260])
                    conv.reset()
                    self._stop.wait(0.5)
                    continue
                if c.music_passthrough:
                    if c.remove_original_vocals and c.isolate_vocals:
                        music = music - center[:, None]
                    music = music * float(c.music_gain)
                else:
                    music = np.zeros_like(music)
                self._ring.write(np.concatenate([vocal[:, None], music], axis=1))
                sung = bool(np.any(vocal))
                with self._lock:
                    if sung:
                        self._last_latency_ms = conv.last_convert_ms
                        self._chunks_sung += 1
                self._set_speaking(sung)
                self._emit_state("singing" if sung else "listening")
        finally:
            try:
                stream.stop()
                stream.close()
            except Exception:
                pass


__all__ = [
    "DEFAULT_SAMPLE_RATE",
    "EchoCanceller",
    "OutputRing",
    "SingAlongConfig",
    "SingAlongError",
    "SingAlongSession",
    "StreamingConverter",
    "apply_gain_and_fade",
    "decode_audio_to_mono_f32",
    "isolate_center_vocals",
    "pcm_to_wav_bytes",
    "resample_audio",
]
