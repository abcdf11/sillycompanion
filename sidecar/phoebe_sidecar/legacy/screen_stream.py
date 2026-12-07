"""Continuous screen feed for Phoebe Chubby.

Instead of occasional screenshots, this captures the primary monitor about once a
second and streams it as live video frames into the Gemini Live session, so Phoebe
always "sees" what you see (like a screen-share in a call).

* frames are only sent when the screen changed, plus a keep-alive frame every few
  seconds, which keeps token use low while staying current
* pauses while blindfolded or while a sensitive window (passwords, banking,
  private browsing...) is in front
* ``request_frame()`` forces an immediate fresh frame (used right after Phoebe
  clicks or types, so she sees the result)
"""

from __future__ import annotations

import io
import logging
import threading
import time
from typing import Any, Callable

import numpy as np
from PIL import Image

from .context_watcher import compute_frame_diff, get_active_window_title, is_sensitive_window

logger = logging.getLogger("phoebe.stream")

MAX_SIDE = 1280  # long side of each streamed frame


def primary_monitor(sct: Any) -> dict[str, int]:
    return sct.monitors[1] if len(sct.monitors) > 1 else sct.monitors[0]


class ScreenStreamer:
    """Background thread that pushes JPEG frames to ``sink(jpeg_bytes)``."""

    def __init__(
        self,
        sink: Callable[[bytes], None],
        fps: float = 1.0,
        keepalive: float = 4.0,
        change_threshold: float = 0.004,
    ) -> None:
        self._sink = sink
        self._interval = 1.0 / max(0.2, min(fps, 2.0))
        self._keepalive = keepalive
        self._threshold = change_threshold
        self._paused = False
        self._force = threading.Event()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self.frames_sent = 0

    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, name="PhoebeScreenStream", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self._force.set()
        if self._thread is not None and self._thread.is_alive():
            self._thread.join(timeout=3.0)

    def set_paused(self, paused: bool) -> None:
        self._paused = paused

    def request_frame(self) -> None:
        self._force.set()

    def _loop(self) -> None:
        try:
            import mss
        except ImportError:
            logger.warning("mss not installed; live screen feed disabled.")
            return
        prev: np.ndarray | None = None
        last_sent = 0.0
        with mss.mss() as sct:
            while not self._stop.is_set():
                forced = self._force.wait(self._interval)
                self._force.clear()
                if self._stop.is_set():
                    break
                if self._paused:
                    prev = None
                    continue
                title = get_active_window_title()
                if is_sensitive_window(title):
                    prev = None
                    continue
                try:
                    raw = sct.grab(primary_monitor(sct))
                    img = Image.frombytes("RGB", raw.size, raw.bgra, "raw", "BGRX")
                except Exception as exc:
                    logger.debug("Screen grab failed: %s", exc)
                    continue
                small = np.asarray(img.resize((160, 90), Image.Resampling.BILINEAR).convert("L"))
                now = time.monotonic()
                changed = prev is None or compute_frame_diff(prev, small) >= self._threshold
                if not (forced or changed or now - last_sent >= self._keepalive):
                    continue
                prev = small
                scale = MAX_SIDE / float(max(img.size))
                if scale < 1.0:
                    img = img.resize((int(img.width * scale), int(img.height * scale)), Image.Resampling.BILINEAR)
                buf = io.BytesIO()
                img.save(buf, format="JPEG", quality=70)
                try:
                    self._sink(buf.getvalue())
                    self.frames_sent += 1
                    last_sent = now
                except Exception as exc:
                    logger.debug("Frame sink failed: %s", exc)


__all__ = ["ScreenStreamer", "primary_monitor"]
