"""Lets Phoebe hear what your PC is playing (videos, music, games, calls...).

Records the default speaker output through Windows WASAPI loopback (the
``soundcard`` package), cuts it into clips around stretches of sound, and asks a
fast Gemini model to transcribe the speech (any language) and describe music and
sounds. The result arrives as a silent "[PC audio notes]" message in Phoebe's
live context - exactly like the screen notes - so she knows what the video is
saying or which song is on, and it can flag things worth a comment.

* capture is dropped while Phoebe herself is talking, so she doesn't hear her own
  voice coming out of your speakers
* toggle from the tray ("Listen To PC Audio")
"""

from __future__ import annotations

import io
import json
import logging
import re
import threading
import time
import wave
from typing import Any, Callable

import numpy as np

logger = logging.getLogger("phoebe.pcaudio")

RATE = 16000
BLOCK = 0.5  # seconds per recorder read
SOUND_RMS = 0.006  # level counted as "something is playing"
MODELS = ("gemini-3.5-flash-lite", "gemini-3.5-flash", "gemini-3.8-flash", "gemini-2.5-flash")

PROMPT = """This is a clip of the audio currently playing on the user's PC (from a video, music, game, call, etc.).
What is on their screen right now: "{screen}"
Previous audio notes: "{previous}"

Reply with ONLY a JSON object:
{{
  "kind": "speech" | "music" | "game" | "mixed" | "noise",
  "transcript": "exact words spoken, in the original language (empty if none)",
  "summary": "1-3 sentences: who/what is talking or playing, the song/artist or genre if music (name it if you recognise it), notable sounds, and what is going on",
  "interesting": true or false - true only if something funny/notable happens that a witty friend would comment on,
  "hint": "if interesting, short note on what is notable; else empty"
}}
Never invent words you cannot hear."""


class PcAudioListener:
    """Calls ``on_note(text, interesting, hint)`` from a background thread."""

    def __init__(
        self,
        api_key: str,
        on_note: Callable[[str, bool, str], None],
        is_suppressed: Callable[[], bool] = lambda: False,
        screen_context: Callable[[], str] = lambda: "",
        min_interval: float = 8.0,
        max_clip: float = 20.0,
        output_device: str = "",
    ) -> None:
        self._api_key = api_key
        self._on_note = on_note
        self._is_suppressed = is_suppressed
        self._screen_context = screen_context
        self._min_interval = min_interval
        self._max_clip = max_clip
        self._output_device = (output_device or "").strip()
        self._paused = False
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._worker: threading.Thread | None = None
        self._client: Any = None
        self._model_idx = 0
        self.last_note = ""
        self.available = True

    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, name="PhoebePcAudio", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread is not None and self._thread.is_alive():
            self._thread.join(timeout=3.0)

    def set_paused(self, paused: bool) -> None:
        self._paused = paused

    # ------------------------------------------------------------------
    def _loop(self) -> None:
        import warnings

        try:
            import soundcard as sc
        except Exception as exc:
            logger.warning("PC audio listening disabled (soundcard unavailable): %s", exc)
            self.available = False
            return
        # soundcard installs an "always" filter on import; override it afterwards
        warnings.filterwarnings("ignore", message="data discontinuity")
        while not self._stop.is_set():
            try:
                speaker = None
                if self._output_device:
                    from ..voice.devices import parse_device_spec

                    _, clean_name, _ = parse_device_spec(self._output_device)
                    low = (clean_name or self._output_device).lower()
                    speaker = next(
                        (s for s in sc.all_speakers() if low in str(getattr(s, "name", "")).lower()),
                        None,
                    )
                if speaker is None:
                    speaker = sc.default_speaker()
                loop_mic = sc.get_microphone(speaker.name, include_loopback=True)
                logger.info("Listening to PC audio on: %s", speaker.name)
                with loop_mic.recorder(samplerate=RATE, channels=1, blocksize=1024) as rec:
                    self._record(rec, sc, speaker.name)
            except Exception as exc:
                logger.warning("PC audio capture error: %s; retrying", exc)
                self._stop.wait(3.0)

    def _record(self, rec: Any, sc: Any, speaker_name: str) -> None:
        clip: list[np.ndarray] = []
        voiced = 0.0
        silence = 0.0
        last_sent = 0.0
        last_device_check = time.monotonic()
        frames = int(RATE * BLOCK)
        while not self._stop.is_set():
            data = rec.record(numframes=frames)
            mono = np.asarray(data, dtype=np.float32).reshape(-1)
            now = time.monotonic()
            if not self._output_device and now - last_device_check > 5.0:  # follow default-output changes (headset <-> speakers)
                last_device_check = now
                try:
                    if sc.default_speaker().name != speaker_name:
                        return
                except Exception:
                    pass
            if self._paused or self._is_suppressed():
                clip, voiced, silence = [], 0.0, 0.0
                continue
            rms = float(np.sqrt(np.mean(mono * mono))) if mono.size else 0.0
            if rms >= SOUND_RMS:
                clip.append(mono)
                voiced += BLOCK
                silence = 0.0
            elif clip:
                clip.append(mono)
                silence += BLOCK
            length = len(clip) * BLOCK
            ready = clip and (
                length >= self._max_clip or (silence >= 1.5 and voiced >= 2.0)
            )
            if clip and silence >= 1.5 and voiced < 2.0:
                clip, voiced, silence = [], 0.0, 0.0  # just a blip
                continue
            if not ready or now - last_sent < self._min_interval:
                if length > self._max_clip * 1.5:  # waiting on cooldown: keep only the recent tail
                    clip = clip[-int(self._max_clip / BLOCK):]
                continue
            if self._worker is not None and self._worker.is_alive():
                continue  # previous clip still being analysed
            audio = np.concatenate(clip)
            clip, voiced, silence = [], 0.0, 0.0
            last_sent = now
            self._worker = threading.Thread(target=self._analyse, args=(audio,), daemon=True)
            self._worker.start()

    def _analyse(self, audio: np.ndarray) -> None:
        from google import genai
        from google.genai import types

        if self._client is None:
            self._client = genai.Client(api_key=self._api_key)
        peak = float(np.max(np.abs(audio))) or 1.0
        pcm = (np.clip(audio / max(peak, 0.05) * 0.9, -1, 1) * 32767).astype("<i2").tobytes()
        buf = io.BytesIO()
        with wave.open(buf, "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(RATE)
            w.writeframes(pcm)
        prompt = PROMPT.format(screen=(self._screen_context() or "unknown")[:500], previous=self.last_note[:400] or "none")
        for attempt in range(len(MODELS)):
            idx = (self._model_idx + attempt) % len(MODELS)
            try:
                resp = self._client.models.generate_content(
                    model=MODELS[idx],
                    contents=[types.Part.from_bytes(data=buf.getvalue(), mime_type="audio/wav"), prompt],
                    config={"response_mime_type": "application/json", "temperature": 0.1},
                )
                self._model_idx = idx
                break
            except Exception as exc:
                logger.info("PC audio model %s failed: %s", MODELS[idx], str(exc)[:140])
        else:
            return
        parsed = _parse(resp.text or "")
        if parsed is None:
            return
        text, interesting, hint = parsed
        self.last_note = text
        try:
            self._on_note(text, interesting, hint)
        except Exception as exc:
            logger.debug("on_note failed: %s", exc)


def _parse(text: str) -> tuple[str, bool, str] | None:
    m = re.search(r"\{.*\}", text or "", re.S)
    try:
        data = json.loads(m.group(0) if m else text)
    except (ValueError, AttributeError, TypeError):
        return None
    kind = str(data.get("kind") or "").strip()
    if kind == "noise" and not data.get("transcript"):
        return None
    summary = str(data.get("summary") or "").strip()
    transcript = str(data.get("transcript") or "").strip()
    if not summary and not transcript:
        return None
    out = f"({kind}) {summary}"
    if transcript:
        out += f' Heard: "{transcript[:700]}"'
    return out, bool(data.get("interesting")), str(data.get("hint") or "").strip()[:200]


__all__ = ["PcAudioListener"]
