"""Playback coordinator for modular TTS adapters with timed viseme sampling."""

from __future__ import annotations

import asyncio
import logging
import tempfile
import time
from pathlib import Path
from typing import Any, Awaitable, Callable

from .adapters import TtsResult, synthesize_tts
from .visemes import sample_viseme

logger = logging.getLogger("phoebe.sidecar.voice")


class VoiceManager:
    """Runs modular TTS adapters off-thread, plays audio via pygame, and tracks visemes."""

    def __init__(
        self,
        *,
        on_speaking: Callable[[bool], Awaitable[None]] | None = None,
        on_status: Callable[[str, str], Awaitable[None]] | None = None,
    ) -> None:
        self._on_speaking = on_speaking
        self._on_status = on_status
        self._out_dir = Path(tempfile.gettempdir()) / "sillycompanion_tts"
        self._out_dir.mkdir(parents=True, exist_ok=True)
        self._speaking = False
        self._play_started = 0.0
        self._current: TtsResult | None = None
        self._task: asyncio.Task[None] | None = None
        self._stop_event = asyncio.Event()

    @property
    def is_speaking(self) -> bool:
        return self._speaking

    def get_current_viseme(self) -> tuple[float, str]:
        if not self._speaking or self._current is None:
            return 0.0, "sil"
        elapsed = max(0.0, time.monotonic() - self._play_started)
        env = self._current.envelope
        fallback_amp = 0.0
        if env:
            idx = min(len(env) - 1, max(0, int(elapsed * 60)))
            fallback_amp = float(env[idx])
        return sample_viseme(self._current.visemes, elapsed, fallback_amp)

    async def stop(self) -> None:
        self._stop_event.set()
        if self._task is not None and not self._task.done():
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
        self._stop_pygame()
        await self._set_speaking(False)

    def _stop_pygame(self) -> None:
        try:
            import pygame

            if pygame.mixer.get_init():
                pygame.mixer.music.stop()
                if hasattr(pygame.mixer.music, "unload"):
                    pygame.mixer.music.unload()
        except Exception:
            pass

    async def _set_speaking(self, val: bool) -> None:
        if self._speaking == val:
            return
        self._speaking = val
        if self._on_speaking is not None:
            await self._on_speaking(val)

    def speak(self, text: str, settings: dict[str, Any]) -> None:
        if self._task is not None and not self._task.done():
            self._task.cancel()
        self._stop_event = asyncio.Event()
        self._task = asyncio.create_task(self._run_speak(text, settings))

    async def _run_speak(self, text: str, settings: dict[str, Any]) -> None:
        result: TtsResult | None = None
        loop = asyncio.get_running_loop()
        try:
            result = await synthesize_tts(text, settings, self._out_dir)
            if self._stop_event.is_set():
                return
            self._current = result
            await asyncio.to_thread(self._play_file, result.audio_path, loop)
        except asyncio.CancelledError:
            self._stop_pygame()
            raise
        except Exception as exc:
            if self._on_status is not None:
                await self._on_status("voice", f"TTS failed ({settings.get('tts_provider', 'edge')}): {exc}")
        finally:
            await self._set_speaking(False)
            self._current = None
            if result is not None:
                try:
                    result.audio_path.unlink(missing_ok=True)
                except OSError:
                    pass

    def _play_file(self, path: Path, loop: asyncio.AbstractEventLoop | None = None) -> None:
        import pygame

        if not pygame.mixer.get_init():
            pygame.mixer.init()
        pygame.mixer.music.load(str(path))
        self._play_started = time.monotonic()
        self._speaking = True
        if self._on_speaking is not None and loop is not None and loop.is_running():
            asyncio.run_coroutine_threadsafe(self._on_speaking(True), loop)
        pygame.mixer.music.play()
        while pygame.mixer.music.get_busy() and not self._stop_event.is_set():
            time.sleep(0.05)
        if self._stop_event.is_set():
            pygame.mixer.music.stop()
        if hasattr(pygame.mixer.music, "unload"):
            pygame.mixer.music.unload()


__all__ = ["VoiceManager"]
