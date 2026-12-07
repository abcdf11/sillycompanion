"""Free two-way voice engine (edge-tts + pygame + faster-whisper + sounddevice VAD)."""

from __future__ import annotations

import asyncio
import collections
import logging
import math
import os
import queue
import re
import tempfile
import threading
import time
import uuid
from pathlib import Path
from typing import Any

import numpy as np

from .signals import QObject, pyqtSignal

logger = logging.getLogger("phoebe.voice")

TTS_VOICE = "en-US-AnaNeural"
TTS_PITCH = "+18Hz"
TTS_RATE = "+10%"

SAMPLE_RATE = 16000
CHUNK_SAMPLES = 512  # ~32ms per chunk

SFX_LINES: dict[str, str] = {
    "thinking": "Hmm, let me see.",
    "giggle": "Hehe, okay then.",
    "sigh": "Ugh, seriously?",
    "excuse_me": "Excuse me?",
    "uh_oh": "Uh oh, what are you doing?",
    "poke": "Hey! Watch the cheeks!",
    "grab": "Whoa, put me down!",
}

_WHISPER_HALLUCINATIONS = {
    "",
    ".",
    "...",
    "thank you",
    "thank you.",
    "thanks for watching",
    "thanks for watching.",
    "you",
    "bye",
    "bye.",
    "subtitles by the amara.org community",
}


def extract_amplitude_envelope(audio_path: Path, fps: int = 60) -> list[float]:
    """Decode an audio file into a normalized 0..1 RMS envelope at ``fps`` Hz."""
    # Strategy 1: PyAV (bundled with faster-whisper)
    try:
        import av

        samples: list[np.ndarray] = []
        sr = 24000
        with av.open(str(audio_path)) as container:
            stream = next((s for s in container.streams if s.type == "audio"), None)
            if stream is not None:
                sr = stream.rate or 24000
                for frame in container.decode(stream):
                    arr = frame.to_ndarray()
                    if arr.ndim > 1:
                        arr = np.mean(arr, axis=0)
                    samples.append(arr.astype(np.float32))
        if samples:
            mono = np.concatenate(samples)
            return _rms_envelope_from_samples(mono, sr, fps)
    except Exception:
        pass

    # Strategy 2: pygame.mixer.Sound + pygame.sndarray
    try:
        import pygame

        if pygame.mixer.get_init():
            snd = pygame.mixer.Sound(str(audio_path))
            arr = pygame.sndarray.array(snd).astype(np.float32)
            if arr.ndim > 1:
                arr = np.mean(arr, axis=1)
            sr = pygame.mixer.get_init()[0]
            return _rms_envelope_from_samples(arr, sr, fps)
    except Exception:
        pass

    return []


def _rms_envelope_from_samples(samples: np.ndarray, sample_rate: int, fps: int) -> list[float]:
    if samples.size == 0 or sample_rate <= 0:
        return []
    max_val = float(np.max(np.abs(samples)))
    if max_val > 1e-6:
        samples = samples / max_val
    hop = max(1, int(sample_rate // fps))
    usable = (samples.size // hop) * hop
    if usable == 0:
        return []
    blocks = samples[:usable].reshape(-1, hop)
    rms = np.sqrt(np.mean(blocks * blocks, axis=1))
    peak = float(np.percentile(rms, 97)) if rms.size > 0 else 1.0
    if peak < 1e-5:
        peak = 1.0
    norm = np.clip(rms / peak, 0.0, 1.0)
    return [float(v) for v in norm]


class VoiceEngine(QObject):
    """Handles edge-tts playback, /sfx_cache reactions, lip-sync, and Whisper STT."""

    speech_transcribed = pyqtSignal(str)
    listening_state_changed = pyqtSignal(bool)
    barge_in_detected = pyqtSignal()
    speaking_state_changed = pyqtSignal(bool)
    mic_status_changed = pyqtSignal(bool, str)  # available, message
    tts_status_changed = pyqtSignal(bool, str)  # ok, message

    def __init__(
        self,
        sfx_dir: Path | None = None,
        parent: QObject | None = None,
        enable_stt: bool = True,
    ) -> None:
        super().__init__(parent)
        self.sfx_dir = sfx_dir or (Path(__file__).resolve().parent / "sfx_cache")
        self.sfx_dir.mkdir(parents=True, exist_ok=True)

        self._stop_event = threading.Event()
        self._muted = False
        self._ptt_active = False
        self._state_lock = threading.Lock()
        self._ptt_chunks: list[np.ndarray] = []
        self._ptt_capture_lock = threading.Lock()

        # Audio output / lip-sync state
        self._mixer_ready = False
        self._speaking = False
        self._speech_gen = 0
        self._speech_queue: queue.Queue[tuple[int, str]] = queue.Queue()
        self._playback_start = 0.0
        self._envelope: list[float] = []
        self._smoothed_amp = 0.0
        self._current_temp_audio: Path | None = None

        # STT / VAD state
        self._whisper_model: Any = None
        self._audio_queue: queue.Queue[np.ndarray] = queue.Queue()
        self._queue_for_stt = enable_stt
        self._mic_stream: Any = None
        self._mic_available = False
        self.input_device: str = ""

        self._init_mixer()

        self._tts_thread = threading.Thread(target=self._tts_worker_loop, name="PhoebeTTS", daemon=True)
        self._tts_thread.start()

        self._sfx_thread = threading.Thread(target=self._ensure_sfx_cache, name="PhoebeSFXWarm", daemon=True)
        # Reactions synthesize on demand through the coordinator.

        # In live-call mode the LiveBrain owns the mic, so skip local Whisper listening.
        self._stt_thread = threading.Thread(target=self._stt_worker_loop, name="PhoebeSTT", daemon=True)
        if enable_stt:
            self._stt_thread.start()

    @property
    def is_muted(self) -> bool:
        with self._state_lock:
            return self._muted

    @property
    def is_speaking(self) -> bool:
        with self._state_lock:
            return self._speaking

    def set_muted(self, muted: bool) -> None:
        with self._state_lock:
            self._muted = muted
        if muted:
            self.listening_state_changed.emit(False)

    @staticmethod
    def _clean_for_tts(text: str) -> str:
        """Strip emotion/action tags and basic Markdown before TTS synthesis."""
        cleaned = re.sub(r"\[(?:EMOTION|ACTION):[^\]]+\]", " ", text or "", flags=re.IGNORECASE)
        cleaned = re.sub(r"^\s{0,3}#{1,6}\s+", "", cleaned, flags=re.MULTILINE)
        cleaned = re.sub(r"[`*_~]+", "", cleaned)
        return re.sub(r"\s+", " ", cleaned).strip()

    def ensure_whisper_loaded(self) -> Any:
        """Load cached faster-whisper tiny.en model once on CPU."""
        if self._whisper_model is not None:
            return self._whisper_model
        from faster_whisper import WhisperModel

        try:
            self._whisper_model = WhisperModel(
                "tiny.en", device="cpu", compute_type="int8", local_files_only=True
            )
        except Exception as exc:
            raise RuntimeError(
                "Whisper tiny.en is not cached. Click 'Download Whisper tiny.en' in Desktop companion settings first."
            ) from exc
        logger.info("Loaded faster-whisper tiny.en on CPU.")
        return self._whisper_model

    def start_ptt(self) -> None:
        with self._ptt_capture_lock:
            self._ptt_chunks.clear()
        with self._state_lock:
            self._ptt_active = True
        self.stop_speaking()
        self.listening_state_changed.emit(True)

    def stop_ptt(self) -> None:
        with self._state_lock:
            self._ptt_active = False

    def take_ptt_audio(self) -> list[np.ndarray]:
        """Stop PTT capture and atomically return captured audio chunks."""
        with self._state_lock:
            self._ptt_active = False
        with self._ptt_capture_lock:
            chunks = list(self._ptt_chunks)
            self._ptt_chunks.clear()
        self.listening_state_changed.emit(False)
        return chunks

    def transcribe_chunks(self, chunks: list[np.ndarray], *, emit: bool = True) -> str:
        """Transcribe already-captured audio chunks using cached Whisper."""
        return self._finalize_utterance(chunks, emit=emit)

    def speak(self, text: str) -> None:
        """Synthesize and play ``text`` via edge-tts, replacing any pending queue."""
        clean = self._clean_for_tts(text)
        if not clean:
            return
        with self._state_lock:
            self._speech_gen += 1
            gen = self._speech_gen
        # Drain stale queued utterances
        while not self._speech_queue.empty():
            try:
                self._speech_queue.get_nowait()
            except queue.Empty:
                break
        self._stop_mixer_playback()
        self._speech_queue.put((gen, clean))

    def play_sfx(self, key: str) -> bool:
        """Play a zero-latency pre-generated reaction from ``sfx_cache`` if idle."""
        path = self.sfx_dir / f"{key}.mp3"
        if not path.is_file() or not self._mixer_ready:
            return False
        if self.is_speaking:
            return False
        self._play_audio_file(path, delete_after=False)
        return True

    def stop_speaking(self) -> None:
        """Immediately halt TTS playback (used for barge-in & push-to-talk)."""
        with self._state_lock:
            self._speech_gen += 1
        while not self._speech_queue.empty():
            try:
                self._speech_queue.get_nowait()
            except queue.Empty:
                break
        self._stop_mixer_playback()

    def get_current_amplitude(self) -> float:
        """Return smoothed 0.0..1.0 mouth amplitude synced to active audio playback."""
        with self._state_lock:
            speaking = self._speaking
            start = self._playback_start
            env = self._envelope

        if not speaking:
            self._smoothed_amp *= 0.65
            return self._smoothed_amp if self._smoothed_amp > 0.02 else 0.0

        elapsed = max(0.0, time.monotonic() - start)
        if env:
            idx = int(elapsed * 60.0)
            target = env[idx] if 0 <= idx < len(env) else 0.0
        else:
            # Smooth procedural cadence fallback if decoder couldn't read envelope
            target = 0.45 + 0.35 * math.sin(elapsed * 18.0) * math.cos(elapsed * 7.3)
            target = max(0.05, min(1.0, target))

        self._smoothed_amp = 0.55 * target + 0.45 * self._smoothed_amp
        return float(max(0.0, min(1.0, self._smoothed_amp)))

    def shutdown(self) -> None:
        self._stop_event.set()
        self.stop_speaking()
        if self._mic_stream is not None:
            try:
                self._mic_stream.stop()
                self._mic_stream.close()
            except Exception:
                pass
            self._mic_stream = None
        for t in (self._tts_thread, self._stt_thread):
            if t.is_alive():
                t.join(timeout=2.5)
        try:
            import pygame

            if pygame.mixer.get_init():
                pygame.mixer.quit()
        except Exception:
            pass

    # ------------------------------------------------------------------
    # Audio output / TTS / SFX internals
    # ------------------------------------------------------------------
    def _init_mixer(self) -> None:
        try:
            import pygame

            pygame.mixer.init(frequency=24000, channels=1, buffer=1024)
            self._mixer_ready = True
        except Exception as exc:
            logger.warning("pygame.mixer failed to initialize (no audio output?): %s", exc)
            self._mixer_ready = False

    def _stop_mixer_playback(self) -> None:
        if self._mixer_ready:
            try:
                import pygame

                if pygame.mixer.get_init():
                    pygame.mixer.music.stop()
                    pygame.mixer.music.unload()
            except Exception:
                pass
        with self._state_lock:
            was_speaking = self._speaking
            self._speaking = False
            self._envelope = []
        if was_speaking:
            self.speaking_state_changed.emit(False)

    async def _synthesize_mp3(self, text: str, out_path: Path) -> bool:
        import edge_tts

        communicate = edge_tts.Communicate(
            text=text,
            voice=TTS_VOICE,
            pitch=TTS_PITCH,
            rate=TTS_RATE,
        )
        await communicate.save(str(out_path))
        return out_path.is_file() and out_path.stat().st_size > 0

    def _ensure_sfx_cache(self) -> None:
        try:
            import edge_tts  # noqa: F401
        except ImportError:
            return

        for key, phrase in SFX_LINES.items():
            if self._stop_event.is_set():
                return
            out_path = self.sfx_dir / f"{key}.mp3"
            if out_path.is_file() and out_path.stat().st_size > 256:
                continue
            try:
                asyncio.run(self._synthesize_mp3(phrase, out_path))
            except Exception as exc:
                logger.debug("Could not pre-generate sfx %s: %s", key, exc)

    def _tts_worker_loop(self) -> None:
        while not self._stop_event.is_set():
            try:
                gen, text = self._speech_queue.get(timeout=0.3)
            except queue.Empty:
                continue

            with self._state_lock:
                if gen != self._speech_gen:
                    continue

            tmp_path = Path(tempfile.gettempdir()) / f"phoebe_tts_{uuid.uuid4().hex[:10]}.mp3"
            try:
                ok = asyncio.run(self._synthesize_mp3(text, tmp_path))
                with self._state_lock:
                    stale = gen != self._speech_gen
                if stale or not ok:
                    self._delete_file(tmp_path)
                    if not stale and not ok:
                        self.tts_status_changed.emit(False, "Voice synthesis returned empty audio.")
                    continue

                self._play_audio_file(tmp_path, delete_after=True, expected_gen=gen)
            except Exception as exc:
                logger.warning("edge-tts synthesis failed: %s", exc)
                self.tts_status_changed.emit(False, f"Voice playback failed: {exc}")
                self._delete_file(tmp_path)

    def _play_audio_file(
        self,
        audio_path: Path,
        delete_after: bool,
        expected_gen: int | None = None,
    ) -> None:
        if not self._mixer_ready:
            self._init_mixer()
        else:
            try:
                import pygame

                if not pygame.mixer.get_init():
                    self._init_mixer()
            except Exception:
                self._init_mixer()

        if not self._mixer_ready:
            self.tts_status_changed.emit(False, "Audio output device unavailable; showing subtitles only.")
            # Simulate brief speaking state for subtitle visibility even without audio device
            with self._state_lock:
                self._speaking = True
                self._playback_start = time.monotonic()
                self._envelope = []
            self.speaking_state_changed.emit(True)
            time.sleep(1.5)
            with self._state_lock:
                self._speaking = False
            self.speaking_state_changed.emit(False)
            if delete_after:
                self._delete_file(audio_path)
            return

        import pygame

        env = extract_amplitude_envelope(audio_path, fps=60)
        with self._state_lock:
            if expected_gen is not None and expected_gen != self._speech_gen:
                if delete_after:
                    self._delete_file(audio_path)
                return
            self._envelope = env
            self._playback_start = time.monotonic()
            self._speaking = True
            self._current_temp_audio = audio_path if delete_after else None

        self.speaking_state_changed.emit(True)

        try:
            pygame.mixer.music.load(str(audio_path))
            pygame.mixer.music.play()
            while not self._stop_event.is_set():
                with self._state_lock:
                    if expected_gen is not None and expected_gen != self._speech_gen:
                        break
                    if not self._speaking:
                        break
                if not pygame.mixer.music.get_busy():
                    break
                time.sleep(0.03)
        except Exception as exc:
            logger.warning("Audio playback error: %s", exc)
            self.tts_status_changed.emit(False, f"Voice playback failed: {exc}")
        finally:
            try:
                pygame.mixer.music.stop()
                pygame.mixer.music.unload()
            except Exception:
                pass
            with self._state_lock:
                self._speaking = False
                self._envelope = []
                self._current_temp_audio = None
            self.speaking_state_changed.emit(False)
            if delete_after:
                self._delete_file(audio_path)

    @staticmethod
    def _delete_file(path: Path) -> None:
        try:
            if path.is_file():
                path.unlink()
        except OSError:
            pass

    # ------------------------------------------------------------------
    # STT / VAD / Barge-In internals
    # ------------------------------------------------------------------
    @staticmethod
    def _pick_input_device(sd: Any, wanted: str = "") -> Any:
        """Select a configured input device (UI setting or PHOEBE_MIC_DEVICE), or default."""
        spec = (wanted or os.environ.get("PHOEBE_MIC_DEVICE", "")).strip()
        if not spec:
            return None
        from ..voice.devices import resolve_audio_device

        idx = resolve_audio_device(sd, spec, "input")
        if idx is None:
            logger.warning("Configured microphone %r not found; using system default.", spec)
        return idx

    def _open_mic_stream(self, sd: Any, device_spec: str | None = None) -> tuple[str, int] | None:
        """Open the mic at a rate it supports and resample to 16 kHz in 512-sample chunks.

        Many Windows / Bluetooth mics reject 16 kHz outright, so try the device's
        native rate first and resample here instead of failing.
        """
        chosen = device_spec if device_spec is not None else getattr(self, "input_device", "")
        device = self._pick_input_device(sd, chosen)
        try:
            info = sd.query_devices(device, kind="input")
        except Exception as exc:
            logger.warning("No input device available: %s", exc)
            return None

        native = int(info.get("default_samplerate") or SAMPLE_RATE)
        rates = []
        for r in (native, SAMPLE_RATE, 48000, 44100):
            if r not in rates:
                rates.append(r)

        for rate in rates:
            pending = [np.zeros(0, dtype=np.float32)]
            ratio = SAMPLE_RATE / float(rate)

            def _callback(indata: np.ndarray, _frames: int, _time_info: Any, status: Any,
                          _ratio: float = ratio, _pending: list = pending) -> None:
                if status:
                    logger.debug("Audio input status: %s", status)
                mono = indata[:, 0].astype(np.float32)
                if abs(_ratio - 1.0) > 1e-6 and mono.size:
                    n_out = max(1, int(round(mono.size * _ratio)))
                    mono = np.interp(
                        np.linspace(0, mono.size - 1, n_out), np.arange(mono.size), mono
                    ).astype(np.float32)
                buf = np.concatenate((_pending[0], mono))
                while buf.size >= CHUNK_SAMPLES:
                    chunk = buf[:CHUNK_SAMPLES].copy()
                    state_lock = getattr(self, "_state_lock", None)
                    if state_lock is not None:
                        with state_lock:
                            ptt_on = bool(getattr(self, "_ptt_active", False))
                        if ptt_on:
                            with self._ptt_capture_lock:
                                self._ptt_chunks.append(chunk)
                    if getattr(self, "_queue_for_stt", True):
                        self._audio_queue.put(chunk)
                    buf = buf[CHUNK_SAMPLES:]
                _pending[0] = buf

            try:
                stream = sd.InputStream(
                    device=device,
                    samplerate=rate,
                    channels=1,
                    dtype="float32",
                    blocksize=int(round(CHUNK_SAMPLES / ratio)),
                    callback=_callback,
                )
                stream.start()
            except Exception as exc:
                logger.info("Mic %r refused %d Hz: %s", info.get("name"), rate, exc)
                continue
            self._mic_stream = stream
            logger.info("Microphone opened: %s at %d Hz", info.get("name"), rate)
            return str(info.get("name", "microphone")), rate

        logger.warning("No usable microphone sample rate for %r", info.get("name"))
        return None

    def _stt_worker_loop(self) -> None:
        try:
            import sounddevice as sd
        except ImportError:
            self.mic_status_changed.emit(False, "sounddevice not installed; voice input disabled.")
            return

        stream_info = self._open_mic_stream(sd)
        if stream_info is None:
            self._mic_available = False
            self.mic_status_changed.emit(False, "No microphone detected; text input mode active.")
            return
        dev_name, dev_rate = stream_info
        self._mic_available = True
        self.mic_status_changed.emit(True, f"Microphone active: {dev_name} ({dev_rate} Hz)")

        # Lazy-load faster-whisper tiny.en on CPU so GUI opens immediately.
        # Try the local cache first: the online check alone can take a minute.
        try:
            from faster_whisper import WhisperModel

            try:
                self._whisper_model = WhisperModel(
                    "tiny.en", device="cpu", compute_type="int8", local_files_only=True
                )
            except Exception:
                raise RuntimeError("Whisper tiny.en is not cached. Download it from Companion settings first.")
            logger.info("Loaded faster-whisper tiny.en on CPU.")
        except Exception as exc:
            logger.warning("faster-whisper failed to initialize: %s", exc)
            self.mic_status_changed.emit(False, f"Whisper unavailable: {exc}")
            return

        pre_roll: collections.deque[np.ndarray] = collections.deque(maxlen=10)  # ~320ms
        speech_chunks: list[np.ndarray] = []
        in_speech = False
        silence_frames = 0
        barge_streak = 0
        noise_floor = 0.003
        ptt_recording = False
        last_level_log = time.monotonic()
        level_peak = 0.0

        while not self._stop_event.is_set():
            try:
                chunk = self._audio_queue.get(timeout=0.2)
            except queue.Empty:
                continue

            with self._state_lock:
                muted = self._muted
                ptt = self._ptt_active
                speaking = self._speaking

            # Push-to-talk: record everything while held, transcribe on release
            # (works whether or not hands-free listening is muted).
            if ptt:
                if not ptt_recording:
                    ptt_recording = True
                    in_speech = True
                    speech_chunks = list(pre_roll)
                    self.listening_state_changed.emit(True)
                speech_chunks.append(chunk)
                continue
            if ptt_recording:
                ptt_recording = False
                in_speech = False
                self.listening_state_changed.emit(False)
                captured, speech_chunks = speech_chunks, []
                pre_roll.clear()
                if captured:
                    self._finalize_utterance(captured)
                continue

            if muted:
                in_speech = False
                speech_chunks.clear()
                pre_roll.clear()
                barge_streak = 0
                continue

            rms = float(np.sqrt(np.mean(chunk * chunk)))

            # Adaptive noise floor when idle and quiet
            if not in_speech and not speaking:
                noise_floor = 0.96 * noise_floor + 0.04 * min(rms, 0.03)

            # Quiet (e.g. Bluetooth) headsets often peak around 0.01-0.03 RMS for normal
            # speech, so the floor has to sit well below that.
            normal_thresh = max(0.0055, noise_floor * 3.0)
            barge_thresh = max(0.02, noise_floor * 5.0)

            level_peak = max(level_peak, rms)
            if time.monotonic() - last_level_log >= 15.0:
                logger.debug("Mic level: peak RMS %.4f, noise floor %.4f, trigger %.4f",
                             level_peak, noise_floor, normal_thresh)
                last_level_log = time.monotonic()
                level_peak = 0.0

            if not in_speech:
                pre_roll.append(chunk)
                if speaking:
                    if rms > barge_thresh:
                        barge_streak += 1
                        if barge_streak >= 6:  # ~190ms sustained speech -> real barge-in
                            barge_streak = 0
                            self.stop_speaking()
                            self.barge_in_detected.emit()
                            in_speech = True
                            silence_frames = 0
                            speech_chunks = list(pre_roll)
                            self.listening_state_changed.emit(True)
                    else:
                        barge_streak = 0
                elif rms > normal_thresh:
                    in_speech = True
                    silence_frames = 0
                    speech_chunks = list(pre_roll)
                    self.listening_state_changed.emit(True)
            else:
                speech_chunks.append(chunk)
                if rms > normal_thresh * 0.85:
                    silence_frames = 0
                else:
                    silence_frames += 1

                max_chunks = int((14.0 * SAMPLE_RATE) / CHUNK_SAMPLES)
                if silence_frames >= 22 or len(speech_chunks) >= max_chunks:  # ~700ms pause
                    in_speech = False
                    self.listening_state_changed.emit(False)
                    captured = speech_chunks
                    speech_chunks = []
                    if len(captured) >= 10:  # >= ~320ms
                        self._finalize_utterance(captured)

    def _finalize_utterance(self, chunks: list[np.ndarray], *, emit: bool = True) -> str:
        if self._whisper_model is None or not chunks:
            if not chunks:
                self.mic_status_changed.emit(True, "No audio captured — check your microphone input device.")
            return ""
        audio = np.concatenate(chunks).astype(np.float32)
        audio -= float(np.mean(audio))  # remove DC offset
        peak = float(np.max(np.abs(audio))) if audio.size else 0.0
        if peak < 0.004:
            self.mic_status_changed.emit(True, "Microphone heard silence — check your input device or speak closer.")
            return ""
        # Normalise quiet mics so Whisper hears a healthy level.
        audio = np.clip(audio * min(12.0, 0.9 / peak), -1.0, 1.0).astype(np.float32)

        def _run_transcribe(vad_filter: bool) -> str:
            segments, _info = self._whisper_model.transcribe(
                audio,
                language="en",
                beam_size=1,
                vad_filter=vad_filter,
            )
            return " ".join(seg.text.strip() for seg in segments).strip()

        try:
            text = _run_transcribe(True)
            if not text and audio.size >= int(0.3 * SAMPLE_RATE):
                text = _run_transcribe(False)
            hallucinations = {h.strip(" .!?,") for h in _WHISPER_HALLUCINATIONS}
            if not text or len(text) < 2 or text.lower().strip(" .!?,") in hallucinations:
                self.mic_status_changed.emit(True, "Didn't catch any words — try speaking a bit louder or longer.")
                return ""
            if emit:
                self.speech_transcribed.emit(text)
            return text
        except Exception as exc:
            logger.warning("Whisper transcription error: %s", exc)
            self.mic_status_changed.emit(False, f"Whisper transcription failed: {exc}")
            return ""
