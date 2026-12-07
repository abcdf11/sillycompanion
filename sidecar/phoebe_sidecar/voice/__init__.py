"""Modular TTS adapters and timed viseme pipeline."""

from .adapters import TtsResult, synthesize_tts
from .devices import format_device_spec, list_audio_devices, parse_device_spec, resolve_audio_device
from .local_models import MAX_TTS_MODEL_BYTES, LocalTtsError, LocalTtsModelStore, detect_tts_engine
from .manager import VoiceManager
from .visemes import (
    VISEME_SHAPES,
    clean_speech_text,
    estimate_timed_visemes,
    sample_viseme,
    visemes_from_alignment,
)

__all__ = [
    "VISEME_SHAPES",
    "VoiceManager",
    "TtsResult",
    "synthesize_tts",
    "LocalTtsError",
    "LocalTtsModelStore",
    "MAX_TTS_MODEL_BYTES",
    "detect_tts_engine",
    "format_device_spec",
    "list_audio_devices",
    "parse_device_spec",
    "resolve_audio_device",
    "clean_speech_text",
    "estimate_timed_visemes",
    "visemes_from_alignment",
    "sample_viseme",
]
