"""Modular TTS adapters and timed viseme pipeline."""

from .adapters import TtsResult, synthesize_tts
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
    "clean_speech_text",
    "estimate_timed_visemes",
    "visemes_from_alignment",
    "sample_viseme",
]
