"""Free real-time active window & smart screen-change watcher for Phoebe Chubby."""

from __future__ import annotations

import logging
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image

from .signals import QObject, pyqtSignal

logger = logging.getLogger("phoebe.watcher")

_SENSITIVE_KEYWORDS = (
    "password",
    "1password",
    "bitwarden",
    "keepass",
    "lastpass",
    "dashlane",
    "incognito",
    "inprivate",
    "private browsing",
    "bank",
    "sign in",
    "log in",
    "login",
    "two-factor",
    "authenticator",
    "credential",
)

_IGNORED_WINDOW_TITLES = {
    "",
    "phoebe chubby",
    "program manager",
    "windows input experience",
    "task switching",
    "search",
    "start",
}


def is_sensitive_window(title: str) -> bool:
    """Return True if the active window title suggests passwords, banking, or private auth."""
    low = (title or "").strip().lower()
    if not low:
        return False
    return any(kw in low for kw in _SENSITIVE_KEYWORDS)


def _is_ignored_title(title: str) -> bool:
    low = (title or "").strip().lower()
    return low in _IGNORED_WINDOW_TITLES or low.startswith("phoebe chubby")


def get_active_window_title() -> str:
    """Return the active foreground window title via pygetwindow with cross-platform fallback."""
    try:
        import pygetwindow as gw

        title = gw.getActiveWindowTitle()
        if title:
            return str(title).strip()
        win = gw.getActiveWindow()
        if win is not None and getattr(win, "title", None):
            return str(win.title).strip()
    except Exception:
        pass

    # Cross-platform fallback
    if sys.platform.startswith("win"):
        try:
            import ctypes

            user32 = ctypes.windll.user32
            hwnd = user32.GetForegroundWindow()
            if hwnd:
                length = user32.GetWindowTextLengthW(hwnd)
                if length > 0:
                    buf = ctypes.create_unicode_buffer(length + 1)
                    user32.GetWindowTextW(hwnd, buf, length + 1)
                    return buf.value.strip()
        except Exception:
            pass
    elif sys.platform == "darwin":
        try:
            res = subprocess.run(
                [
                    "osascript",
                    "-e",
                    'tell application "System Events" to get name of first application process whose frontmost is true',
                ],
                capture_output=True,
                text=True,
                timeout=1.5,
                check=False,
            )
            if res.returncode == 0:
                return res.stdout.strip()
        except Exception:
            pass
    else:
        try:
            res = subprocess.run(
                ["xdotool", "getactivewindow", "getwindowname"],
                capture_output=True,
                text=True,
                timeout=1.5,
                check=False,
            )
            if res.returncode == 0:
                return res.stdout.strip()
        except Exception:
            pass

    return ""


def compute_frame_diff(prev_gray: np.ndarray, curr_gray: np.ndarray) -> float:
    """Return normalized Mean Absolute Difference (0.0 .. 1.0) between two grayscale arrays."""
    if prev_gray is None or curr_gray is None:
        return 0.0
    if prev_gray.shape != curr_gray.shape or prev_gray.size == 0:
        return 1.0
    diff = np.abs(curr_gray.astype(np.float32) - prev_gray.astype(np.float32))
    return float(np.mean(diff) / 255.0)


class ContextWatcher(QObject):
    """Watches active app titles and screen visual changes locally at zero cost."""

    app_switched = pyqtSignal(str)  # new_window_title
    major_screen_change = pyqtSignal(str, str)  # screenshot_path, window_title
    idle_triggered = pyqtSignal(str, str)  # window_title, optional_screenshot_path

    def __init__(
        self,
        window_poll_interval: float = 2.0,
        screen_poll_interval: float = 4.0,
        vision_cooldown: float = 75.0,
        diff_threshold: float = 0.14,
        idle_threshold: float = 240.0,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self.window_poll_interval = window_poll_interval
        self.screen_poll_interval = screen_poll_interval
        self.vision_cooldown = max(60.0, min(120.0, vision_cooldown))
        self.diff_threshold = diff_threshold
        self.idle_threshold = idle_threshold

        self._blindfolded = False
        self._state_lock = threading.Lock()
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None

        self._last_confirmed_title = ""
        self._pending_title = ""
        self._pending_since = 0.0

        self._prev_gray: np.ndarray | None = None
        self._last_vision_time = 0.0
        self._last_activity_time = time.monotonic()

    @property
    def is_blindfolded(self) -> bool:
        with self._state_lock:
            return self._blindfolded

    def set_blindfolded(self, blindfolded: bool) -> None:
        """Pause/resume all window tracking and screen capture."""
        with self._state_lock:
            self._blindfolded = blindfolded
            if blindfolded:
                self._prev_gray = None
                self._pending_title = ""

    def notify_activity(self) -> None:
        """Reset idle timer when the user speaks, interacts, or Phoebe responds."""
        with self._state_lock:
            self._last_activity_time = time.monotonic()

    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop_event.clear()
        self._thread = threading.Thread(target=self._loop, name="PhoebeContextWatcher", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop_event.set()
        if self._thread is not None and self._thread.is_alive():
            self._thread.join(timeout=3.0)

    def _loop(self) -> None:
        mss_module = None
        try:
            import mss

            mss_module = mss
        except ImportError:
            logger.warning("mss is not installed; screen-change vision disabled.")

        sct = mss_module.mss() if mss_module is not None else None
        last_window_check = 0.0
        last_screen_check = 0.0

        try:
            while not self._stop_event.is_set():
                now = time.monotonic()
                if self.is_blindfolded:
                    time.sleep(0.5)
                    continue

                current_title = self._last_confirmed_title
                if (now - last_window_check) >= self.window_poll_interval:
                    last_window_check = now
                    current_title = self._poll_window_title(now)

                if sct is not None and (now - last_screen_check) >= self.screen_poll_interval:
                    last_screen_check = now
                    self._poll_screen(sct, now, current_title)

                # Check idle silence
                with self._state_lock:
                    idle_elapsed = now - self._last_activity_time
                if idle_elapsed >= self.idle_threshold:
                    with self._state_lock:
                        self._last_activity_time = now
                    shot = ""
                    if sct is not None and current_title and not is_sensitive_window(current_title):
                        shot = self._capture_compressed_screenshot(sct) or ""
                    self.idle_triggered.emit(current_title or "Desktop", shot)

                time.sleep(0.4)
        finally:
            if sct is not None:
                try:
                    sct.close()
                except Exception:
                    pass

    def _poll_window_title(self, now: float) -> str:
        title = get_active_window_title()
        if _is_ignored_title(title):
            return self._last_confirmed_title

        if title == self._last_confirmed_title:
            self._pending_title = ""
            return title

        # Debounce quick alt-tab flickers (~2.4s)
        if title != self._pending_title:
            self._pending_title = title
            self._pending_since = now
            return self._last_confirmed_title

        if (now - self._pending_since) >= 2.2:
            self._last_confirmed_title = title
            self._pending_title = ""
            if not is_sensitive_window(title):
                self.app_switched.emit(title)
        return self._last_confirmed_title

    def _poll_screen(self, sct: Any, now: float, current_title: str) -> None:
        if is_sensitive_window(current_title):
            self._prev_gray = None
            return

        try:
            monitor = sct.monitors[1] if len(sct.monitors) > 1 else sct.monitors[0]
            raw = sct.grab(monitor)
            img = Image.frombytes("RGB", raw.size, raw.bgra, "raw", "BGRX")
            small_gray = np.asarray(img.resize((160, 90), Image.Resampling.BILINEAR).convert("L"))
        except Exception as exc:
            logger.debug("Screen poll error: %s", exc)
            return

        if self._prev_gray is None:
            self._prev_gray = small_gray
            return

        diff = compute_frame_diff(self._prev_gray, small_gray)
        self._prev_gray = small_gray

        if diff >= self.diff_threshold and (now - self._last_vision_time) >= self.vision_cooldown:
            shot_path = self._save_compressed_image(img)
            if shot_path:
                self._last_vision_time = now
                self.major_screen_change.emit(shot_path, current_title or "Desktop")

    def _capture_compressed_screenshot(self, sct: Any) -> str | None:
        try:
            monitor = sct.monitors[1] if len(sct.monitors) > 1 else sct.monitors[0]
            raw = sct.grab(monitor)
            img = Image.frombytes("RGB", raw.size, raw.bgra, "raw", "BGRX")
            return self._save_compressed_image(img)
        except Exception as exc:
            logger.debug("Screenshot capture error: %s", exc)
            return None

    def _save_compressed_image(self, img: Image.Image) -> str | None:
        try:
            w, h = img.size
            max_width = 1024
            if w > max_width:
                new_h = max(1, int(round(h * (max_width / float(w)))))
                img = img.resize((max_width, new_h), Image.Resampling.LANCZOS)

            out_path = Path(tempfile.gettempdir()) / f"phoebe_snap_{uuid.uuid4().hex[:10]}.jpg"
            img.save(out_path, format="JPEG", quality=72, optimize=True)
            return str(out_path)
        except Exception as exc:
            logger.warning("Failed to save compressed screenshot: %s", exc)
            return None
