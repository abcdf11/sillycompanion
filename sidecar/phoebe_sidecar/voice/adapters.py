"""Modular TTS provider adapters: Edge TTS, Kokoro, ElevenLabs, and GPT-SoVITS."""

from __future__ import annotations

import base64
import json
import urllib.error
import urllib.parse
import urllib.request
import uuid
import wave
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .visemes import clean_speech_text, estimate_timed_visemes, visemes_from_alignment


@dataclass
class TtsResult:
    audio_path: Path
    duration_sec: float = 0.0
    envelope: list[float] = field(default_factory=list)
    visemes: list[dict[str, Any]] = field(default_factory=list)
    provider: str = "edge"


def _no_proxy_opener() -> urllib.request.OpenerDirector:
    return urllib.request.build_opener(urllib.request.ProxyHandler({}))


def _redact(text: str, *secrets: str) -> str:
    out = text
    for s in secrets:
        if s:
            out = out.replace(s, "[redacted]")
    return out


def _audio_duration_and_envelope(audio_path: Path) -> tuple[float, list[float]]:
    if audio_path.suffix.lower() == ".wav":
        try:
            with wave.open(str(audio_path), "rb") as wf:
                frames = wf.getnframes()
                rate = wf.getframerate() or 24000
                dur = frames / float(rate)
                try:
                    from ..legacy.voice_engine import _rms_envelope_from_samples
                    import numpy as np

                    raw = wf.readframes(frames)
                    width = wf.getsampwidth()
                    if width == 2:
                        arr = np.frombuffer(raw, dtype=np.int16).astype(np.float32)
                        if wf.getnchannels() > 1:
                            arr = arr.reshape(-1, wf.getnchannels()).mean(axis=1)
                        return dur, _rms_envelope_from_samples(arr, rate, fps=60)
                except Exception:
                    pass
                return dur, []
        except Exception:
            pass
    try:
        from ..legacy.voice_engine import extract_amplitude_envelope

        env = extract_amplitude_envelope(audio_path, fps=60)
        dur = len(env) / 60.0 if env else 0.0
        return dur, env
    except Exception:
        return 0.0, []


async def _synth_edge(text: str, settings: dict[str, Any], out_dir: Path) -> TtsResult:
    import edge_tts

    voice = str(settings.get("tts_voice") or "en-US-AnaNeural").strip() or "en-US-AnaNeural"
    out_path = out_dir / f"tts_{uuid.uuid4().hex}.mp3"
    comm = edge_tts.Communicate(text, voice, pitch="+12Hz", rate="+8%")
    word_cues: list[dict[str, Any]] = []
    with open(out_path, "wb") as fp:
        async for chunk in comm.stream():
            ctype = chunk.get("type")
            if ctype == "audio":
                fp.write(chunk["data"])
            elif ctype == "WordBoundary":
                offset_sec = float(chunk.get("offset", 0)) / 10_000_000.0
                word = str(chunk.get("text") or "").strip()
                if word:
                    word_cues.append({"t": round(offset_sec, 4), "text": word})

    dur, env = _audio_duration_and_envelope(out_path)
    if dur <= 0.05:
        dur = max(0.8, len(text.split()) * 0.36)
    visemes = estimate_timed_visemes(text, dur, env)
    return TtsResult(audio_path=out_path, duration_sec=dur, envelope=env, visemes=visemes, provider="edge")


async def _synth_kokoro(text: str, settings: dict[str, Any], out_dir: Path) -> TtsResult:
    import asyncio

    url = (str(settings.get("kokoro_url") or "http://127.0.0.1:8880").strip() or "http://127.0.0.1:8880").rstrip("/")
    voice = str(settings.get("kokoro_voice") or "af_heart").strip() or "af_heart"
    out_path = out_dir / f"tts_{uuid.uuid4().hex}.mp3"

    def _call() -> bytes:
        body = json.dumps({"model": "kokoro", "input": text, "voice": voice, "response_format": "mp3"}).encode("utf-8")
        req = urllib.request.Request(
            f"{url}/v1/audio/speech",
            data=body,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with _no_proxy_opener().open(req, timeout=30) as resp:
                return resp.read()
        except urllib.error.URLError as exc:
            raise RuntimeError(f"Kokoro TTS server at {url} unreachable: {exc.reason}") from exc

    data = await asyncio.to_thread(_call)
    out_path.write_bytes(data)
    dur, env = _audio_duration_and_envelope(out_path)
    if dur <= 0.05:
        dur = max(0.8, len(text.split()) * 0.36)
    return TtsResult(
        audio_path=out_path,
        duration_sec=dur,
        envelope=env,
        visemes=estimate_timed_visemes(text, dur, env),
        provider="kokoro",
    )


async def _synth_elevenlabs(text: str, settings: dict[str, Any], out_dir: Path) -> TtsResult:
    import asyncio

    api_key = str(settings.get("elevenlabs_api_key") or "").strip()
    if not api_key:
        raise ValueError("Set your ElevenLabs API key in Desktop companion voice settings.")
    voice_id = str(settings.get("elevenlabs_voice_id") or "21m00Tcm4TlvDq8ikWAM").strip() or "21m00Tcm4TlvDq8ikWAM"
    model_id = str(settings.get("elevenlabs_model_id") or "eleven_flash_v2_5").strip() or "eleven_flash_v2_5"
    out_path = out_dir / f"tts_{uuid.uuid4().hex}.mp3"

    def _call() -> dict[str, Any]:
        endpoint = f"https://api.elevenlabs.io/v1/text-to-speech/{urllib.parse.quote(voice_id)}/with-timestamps"
        body = json.dumps({"text": text, "model_id": model_id}).encode("utf-8")
        req = urllib.request.Request(
            endpoint,
            data=body,
            headers={
                "Content-Type": "application/json",
                "xi-api-key": api_key,
                "Accept": "application/json",
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            detail = _redact(exc.read().decode("utf-8", errors="ignore"), api_key)[:200]
            raise RuntimeError(f"ElevenLabs HTTP {exc.code}: {detail}") from exc
        except Exception as exc:
            raise RuntimeError(_redact(str(exc), api_key)) from exc

    payload = await asyncio.to_thread(_call)
    audio_b64 = payload.get("audio_base64")
    if not isinstance(audio_b64, str) or not audio_b64:
        raise RuntimeError("ElevenLabs did not return audio_base64.")
    out_path.write_bytes(base64.b64decode(audio_b64))
    dur, env = _audio_duration_and_envelope(out_path)
    align = payload.get("alignment") or {}
    chars = align.get("characters") or []
    starts = align.get("character_start_times_seconds") or []
    ends = align.get("character_end_times_seconds") or []
    if chars and starts and ends:
        visemes = visemes_from_alignment(chars, starts, ends)
        if ends:
            dur = max(dur, float(ends[-1]))
    else:
        if dur <= 0.05:
            dur = max(0.8, len(text.split()) * 0.36)
        visemes = estimate_timed_visemes(text, dur, env)
    return TtsResult(audio_path=out_path, duration_sec=dur, envelope=env, visemes=visemes, provider="elevenlabs")


async def _synth_gpt_sovits(text: str, settings: dict[str, Any], out_dir: Path) -> TtsResult:
    import asyncio

    url = (str(settings.get("gpt_sovits_url") or "http://127.0.0.1:9880").strip() or "http://127.0.0.1:9880").rstrip("/")
    ref_audio = str(settings.get("gpt_sovits_ref_audio") or "").strip()
    if not ref_audio:
        raise ValueError("Set GPT-SoVITS reference audio path in Desktop companion voice settings.")
    prompt_text = str(settings.get("gpt_sovits_prompt_text") or "").strip()
    lang = str(settings.get("gpt_sovits_lang") or "en").strip() or "en"
    out_path = out_dir / f"tts_{uuid.uuid4().hex}.wav"

    def _call() -> bytes:
        body = json.dumps(
            {
                "text": text,
                "text_lang": lang,
                "ref_audio_path": ref_audio,
                "prompt_text": prompt_text,
                "prompt_lang": lang,
                "media_type": "wav",
            }
        ).encode("utf-8")
        req = urllib.request.Request(
            f"{url}/tts",
            data=body,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with _no_proxy_opener().open(req, timeout=45) as resp:
                return resp.read()
        except urllib.error.URLError as exc:
            raise RuntimeError(f"GPT-SoVITS server at {url} unreachable: {exc.reason}") from exc

    data = await asyncio.to_thread(_call)
    out_path.write_bytes(data)
    dur, env = _audio_duration_and_envelope(out_path)
    if dur <= 0.05:
        dur = max(0.8, len(text.split()) * 0.36)
    return TtsResult(
        audio_path=out_path,
        duration_sec=dur,
        envelope=env,
        visemes=estimate_timed_visemes(text, dur, env),
        provider="gpt_sovits",
    )


async def synthesize_tts(text: str, settings: dict[str, Any], out_dir: Path) -> TtsResult:
    """Synthesize speech audio and timed visemes via the configured TTS adapter."""
    clean = clean_speech_text(text)
    if not clean:
        raise ValueError("No speakable text.")
    out_dir.mkdir(parents=True, exist_ok=True)
    provider = str(settings.get("tts_provider") or "edge").strip().lower()
    if provider == "kokoro":
        return await _synth_kokoro(clean, settings, out_dir)
    if provider == "elevenlabs":
        return await _synth_elevenlabs(clean, settings, out_dir)
    if provider == "gpt_sovits":
        return await _synth_gpt_sovits(clean, settings, out_dir)
    return await _synth_edge(clean, settings, out_dir)


__all__ = ["TtsResult", "synthesize_tts"]
