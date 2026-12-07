"""Modular TTS provider adapters: Edge TTS, Kokoro, ElevenLabs, GPT-SoVITS, and local models."""

from __future__ import annotations

import asyncio
import base64
import json
import shutil
import subprocess
import urllib.error
import urllib.parse
import urllib.request
import uuid
import wave
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .local_models import LocalTtsModelStore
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
        raise ValueError("Set your ElevenLabs API key in Model & prompts voice settings.")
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
        raise ValueError("Set GPT-SoVITS reference audio path in Model & prompts voice settings.")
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


def _write_pcm16_wav(out_path: Path, samples: Any, sample_rate: int) -> None:
    import numpy as np

    arr = np.asarray(samples, dtype=np.float32)
    arr = np.clip(arr, -1.0, 1.0)
    pcm = (arr * 32767.0).astype("<i2")
    with wave.open(str(out_path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(int(sample_rate or 24000))
        wf.writeframes(pcm.tobytes())


async def _synth_local(
    text: str,
    settings: dict[str, Any],
    out_dir: Path,
    local_tts_store: LocalTtsModelStore | None,
) -> TtsResult:
    if local_tts_store is None:
        raise RuntimeError("Local TTS model store is not initialized.")
    model_id = str(settings.get("local_tts_model_id") or "").strip()
    model = local_tts_store.get_model(model_id) if model_id else None
    if model is None:
        models = local_tts_store.list_models()
        if not models:
            raise ValueError("Import or link a local TTS model under Model & prompts -> Voice engine first.")
        model = local_tts_store.get_model(models[0]["id"])
    assert model is not None

    paths = local_tts_store.resolve_paths(model)
    engine = str(model.get("engine") or "piper_onnx").strip().lower()
    model_name = str(model.get("name") or "Local TTS")

    if engine == "gpt_sovits_ref":
        ref_path = paths.get("ref_audio_path")
        if ref_path is None or not ref_path.is_file():
            raise FileNotFoundError(f"Reference audio file missing for '{model_name}'.")
        patched = dict(settings)
        patched["gpt_sovits_ref_audio"] = str(ref_path)
        if not str(patched.get("gpt_sovits_prompt_text") or "").strip() and model.get("prompt_text"):
            patched["gpt_sovits_prompt_text"] = str(model["prompt_text"])
        if not str(patched.get("gpt_sovits_lang") or "").strip() and model.get("lang"):
            patched["gpt_sovits_lang"] = str(model["lang"])
        res = await _synth_gpt_sovits(text, patched, out_dir)
        res.provider = "local"
        return res

    model_path = paths.get("model_path")
    if model_path is None or not model_path.is_file():
        raise FileNotFoundError(f"ONNX model file missing for '{model_name}'.")

    out_path = out_dir / f"tts_{uuid.uuid4().hex}.wav"
    config_path = paths.get("config_path")

    if engine == "kokoro_onnx":
        voices_path = paths.get("voices_path")
        if voices_path is None or not voices_path.is_file():
            raise ValueError(f"Kokoro ONNX model '{model_name}' also needs a voices file (.bin / .npz / .json).")
        try:
            from kokoro_onnx import Kokoro
        except ImportError as exc:
            raise RuntimeError(
                f"Install Kokoro ONNX (`pip install kokoro-onnx`) to run '{model_name}' locally."
            ) from exc

        voice_name = str(model.get("voice") or settings.get("kokoro_voice") or "af_heart").strip() or "af_heart"
        lang = str(model.get("lang") or "en-us").strip() or "en-us"
        try:
            speed = float(settings.get("local_tts_speed") or 1.0)
        except (TypeError, ValueError):
            speed = 1.0
        speed = max(0.5, min(2.0, speed))

        def _run_kokoro() -> None:
            kokoro = Kokoro(str(model_path), str(voices_path))
            samples, sr = kokoro.create(text, voice=voice_name, speed=speed, lang=lang)
            _write_pcm16_wav(out_path, samples, int(sr))

        await asyncio.to_thread(_run_kokoro)
    else:
        # piper_onnx: prefer Python piper-tts package, fallback to `piper` CLI binary
        try:
            from piper.voice import PiperVoice

            def _run_piper_py() -> None:
                cfg_arg = str(config_path) if config_path and config_path.is_file() else None
                voice_inst = PiperVoice.load(str(model_path), config_path=cfg_arg)
                with wave.open(str(out_path), "wb") as wf:
                    if hasattr(voice_inst, "synthesize_wav"):
                        voice_inst.synthesize_wav(text, wf)
                    elif hasattr(voice_inst, "synthesize") and not hasattr(voice_inst, "synthesize_stream_raw"):
                        voice_inst.synthesize(text, wf)
                    else:
                        sr = int(getattr(getattr(voice_inst, "config", None), "sample_rate", 22050) or 22050)
                        wf.setnchannels(1)
                        wf.setsampwidth(2)
                        wf.setframerate(sr)
                        for raw_chunk in voice_inst.synthesize_stream_raw(text):
                            wf.writeframes(raw_chunk)

            await asyncio.to_thread(_run_piper_py)
        except ImportError:
            piper_bin = shutil.which("piper")
            if not piper_bin:
                raise RuntimeError(
                    f"Install Piper local TTS (`pip install piper-tts` or put `piper` on PATH) to run '{model_name}' locally."
                )

            def _run_piper_cli() -> None:
                cmd = [piper_bin, "--model", str(model_path), "--output_file", str(out_path)]
                if config_path and config_path.is_file():
                    cmd.extend(["--config", str(config_path)])
                proc = subprocess.run(
                    cmd,
                    input=text.encode("utf-8"),
                    capture_output=True,
                    timeout=60,
                    check=False,
                )
                if proc.returncode != 0:
                    err = proc.stderr.decode("utf-8", errors="ignore").strip()[:240]
                    raise RuntimeError(f"Piper CLI exited with {proc.returncode}: {err}")

            await asyncio.to_thread(_run_piper_cli)

    dur, env = _audio_duration_and_envelope(out_path)
    if dur <= 0.05:
        dur = max(0.8, len(text.split()) * 0.36)
    return TtsResult(
        audio_path=out_path,
        duration_sec=dur,
        envelope=env,
        visemes=estimate_timed_visemes(text, dur, env),
        provider="local",
    )


async def synthesize_tts(
    text: str,
    settings: dict[str, Any],
    out_dir: Path,
    local_tts_store: LocalTtsModelStore | None = None,
) -> TtsResult:
    """Synthesize speech audio and timed visemes via the configured TTS adapter."""
    clean = clean_speech_text(text)
    if not clean:
        raise ValueError("No speakable text.")
    out_dir.mkdir(parents=True, exist_ok=True)
    provider = str(settings.get("tts_provider") or "edge").strip().lower()
    if provider == "local":
        return await _synth_local(clean, settings, out_dir, local_tts_store)
    if provider == "kokoro":
        return await _synth_kokoro(clean, settings, out_dir)
    if provider == "elevenlabs":
        return await _synth_elevenlabs(clean, settings, out_dir)
    if provider == "gpt_sovits":
        return await _synth_gpt_sovits(clean, settings, out_dir)
    return await _synth_edge(clean, settings, out_dir)


__all__ = ["TtsResult", "synthesize_tts"]
