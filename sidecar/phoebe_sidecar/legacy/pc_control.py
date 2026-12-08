"""Lets Phoebe use your PC: mouse, keyboard, opening apps and websites.

Exposed to Gemini Live as function-calling tools. Coordinates are given on a
0-1000 grid over the primary monitor (the same frame she sees in the live screen
feed), so she can click what she sees without knowing your resolution.

Windows-only input via ``SendInput`` (no extra dependencies). Safety:
* control can be switched off any time from the tray ("Let Phoebe Use My PC")
* actions are refused while a sensitive window (passwords, banking...) is focused
* no shell / command execution tool is exposed
"""

from __future__ import annotations

import ctypes
import logging
import os
import re
import shutil
import subprocess
import sys
import time
import webbrowser
from pathlib import Path
from typing import Any, Callable
from urllib.parse import quote_plus

from .context_watcher import get_active_window_title, is_sensitive_window

logger = logging.getLogger("phoebe.pc")

IS_WIN = sys.platform.startswith("win")

WINDOW_INDEPENDENT_TOOLS: frozenset[str] = frozenset(
    {"open_url", "open_app", "media_control", "focus_window", "list_windows", "wait", "screenshot"}
)

_DISALLOWED_URL_SCHEMES = ("javascript:", "file:", "data:", "vbscript:", "cmd:", "powershell:")
_UNSAFE_APP_CHARS = re.compile(r"[&|;><`$]")

_SITE_TEMPLATES: dict[str, tuple[str, str]] = {
    "youtube": ("https://www.youtube.com/", "https://www.youtube.com/results?search_query="),
    "google": ("https://www.google.com/", "https://www.google.com/search?q="),
    "wikipedia": ("https://en.wikipedia.org/", "https://en.wikipedia.org/w/index.php?search="),
    "github": ("https://github.com/", "https://github.com/search?q="),
    "reddit": ("https://www.reddit.com/", "https://www.reddit.com/search/?q="),
    "maps": ("https://www.google.com/maps", "https://www.google.com/maps/search/"),
}

_WIN_APP_CANDIDATES: dict[str, list[str]] = {
    "chrome": [
        "chrome.exe",
        r"%ProgramFiles%\Google\Chrome\Application\chrome.exe",
        r"%ProgramFiles(x86)%\Google\Chrome\Application\chrome.exe",
        r"%LocalAppData%\Google\Chrome\Application\chrome.exe",
    ],
    "google chrome": [
        "chrome.exe",
        r"%ProgramFiles%\Google\Chrome\Application\chrome.exe",
        r"%ProgramFiles(x86)%\Google\Chrome\Application\chrome.exe",
        r"%LocalAppData%\Google\Chrome\Application\chrome.exe",
    ],
    "edge": [
        "msedge.exe",
        r"%ProgramFiles(x86)%\Microsoft\Edge\Application\msedge.exe",
        r"%ProgramFiles%\Microsoft\Edge\Application\msedge.exe",
    ],
    "microsoft edge": [
        "msedge.exe",
        r"%ProgramFiles(x86)%\Microsoft\Edge\Application\msedge.exe",
        r"%ProgramFiles%\Microsoft\Edge\Application\msedge.exe",
    ],
    "firefox": [
        "firefox.exe",
        r"%ProgramFiles%\Mozilla Firefox\firefox.exe",
        r"%ProgramFiles(x86)%\Mozilla Firefox\firefox.exe",
    ],
    "notepad": ["notepad.exe"],
    "calc": ["calc.exe"],
    "calculator": ["calc.exe"],
    "explorer": ["explorer.exe"],
    "file explorer": ["explorer.exe"],
    "paint": ["mspaint.exe"],
    "mspaint": ["mspaint.exe"],
    "terminal": ["wt.exe"],
    "windows terminal": ["wt.exe"],
    "wt": ["wt.exe"],
    "code": ["Code.exe", r"%LocalAppData%\Programs\Microsoft VS Code\Code.exe"],
    "vscode": ["Code.exe", r"%LocalAppData%\Programs\Microsoft VS Code\Code.exe"],
    "visual studio code": ["Code.exe", r"%LocalAppData%\Programs\Microsoft VS Code\Code.exe"],
    "spotify": ["Spotify.exe", r"%AppData%\Spotify\Spotify.exe", "uri:spotify:"],
    "discord": ["discord.exe", "uri:discord:"],
    "steam": ["steam.exe", r"%ProgramFiles(x86)%\Steam\steam.exe", "uri:steam:"],
    "settings": ["uri:ms-settings:"],
    "task manager": ["taskmgr.exe"],
    "taskmgr": ["taskmgr.exe"],
}

_MEDIA_ACTION_KEYS: dict[str, str] = {
    "play_pause": "playpause",
    "next": "nexttrack",
    "prev": "prevtrack",
    "stop": "mediastop",
    "volume_up": "volumeup",
    "volume_down": "volumedown",
    "mute": "volumemute",
}


def build_target_url(url_or_search: str, site: str = "auto") -> str:
    """Resolve a direct URL or site-scoped search query safely."""
    target = (url_or_search or "").strip()
    low = target.lower()
    if any(low.startswith(scheme) for scheme in _DISALLOWED_URL_SCHEMES):
        raise ValueError("Disallowed URL scheme.")
    mode = (site or "auto").strip().lower()
    if mode not in ("auto", *_SITE_TEMPLATES):
        mode = "auto"
    if low.startswith(("http://", "https://")):
        return target
    if mode in _SITE_TEMPLATES:
        home_url, search_prefix = _SITE_TEMPLATES[mode]
        if not target:
            return home_url
        return search_prefix + quote_plus(target)
    if not target:
        raise ValueError("empty url")
    if " " in target or "." not in target:
        return "https://www.google.com/search?q=" + quote_plus(target)
    return "https://" + target


def launch_app_fast(name: str, fallback_start_menu: Callable[[str], str] | None = None) -> str:
    """Launch an app directly via known executables/PATH without Start-menu lag when possible."""
    clean = (name or "").strip()
    if not clean or len(clean) > 100:
        raise ValueError("Invalid application name.")
    if any(ch in clean for ch in ("\r", "\n", "\x00")) or _UNSAFE_APP_CHARS.search(clean):
        raise ValueError("Application name contains disallowed characters.")

    if IS_WIN:
        candidates = list(_WIN_APP_CANDIDATES.get(clean.lower(), []))
        if clean not in candidates:
            candidates.append(clean)
        for cand in candidates:
            if cand.startswith("uri:"):
                uri = cand[4:]
                startfile = getattr(os, "startfile", None)
                if startfile is not None:
                    startfile(uri)
                    return f"launched '{clean}' directly"
                continue
            expanded = os.path.expandvars(cand)
            exe_path: str | None = None
            if ("\\" in expanded or "/" in expanded) and Path(expanded).is_file():
                exe_path = expanded
            elif "\\" not in expanded and "/" not in expanded:
                exe_path = shutil.which(expanded)
            if exe_path:
                subprocess.Popen([exe_path], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                return f"launched '{clean}' directly"
        if fallback_start_menu is not None:
            if is_sensitive_window(get_active_window_title()):
                raise RuntimeError("A sensitive window (passwords/banking/login) is focused; refusing Start-menu fallback.")
            return fallback_start_menu(clean)
        raise ValueError(f"Could not find installed app '{clean}'")

    if sys.platform == "darwin":
        if "/" in clean or "\\" in clean:
            raise ValueError("Invalid macOS application name.")
        subprocess.Popen(["open", "-a", clean], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return f"launched '{clean}' directly"

    exe_path = shutil.which(clean) or shutil.which(clean.lower())
    if exe_path:
        subprocess.Popen([exe_path], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return f"launched '{clean}' directly"
    raise ValueError(f"Could not find installed app '{clean}'")

# ----------------------------------------------------------------------
# Tool declarations (Gemini function-calling schema)
# ----------------------------------------------------------------------
_XY = {
    "x": {"type": "INTEGER", "description": "Horizontal position 0-1000 across the screen (0 = left edge)."},
    "y": {"type": "INTEGER", "description": "Vertical position 0-1000 down the screen (0 = top edge)."},
}

TOOL_DECLARATIONS: list[dict[str, Any]] = [
    {
        "name": "click",
        "description": "Click on the user's screen at a point you can see in the live screen feed.",
        "parameters": {
            "type": "OBJECT",
            "properties": {
                **_XY,
                "button": {"type": "STRING", "enum": ["left", "right", "middle"]},
                "double": {"type": "BOOLEAN", "description": "Double-click instead of single click."},
            },
            "required": ["x", "y"],
        },
    },
    {
        "name": "move_mouse",
        "description": "Move the mouse pointer (e.g. to hover something).",
        "parameters": {"type": "OBJECT", "properties": dict(_XY), "required": ["x", "y"]},
    },
    {
        "name": "scroll",
        "description": "Scroll the mouse wheel at a point on screen.",
        "parameters": {
            "type": "OBJECT",
            "properties": {
                **_XY,
                "direction": {"type": "STRING", "enum": ["up", "down"]},
                "amount": {"type": "INTEGER", "description": "Wheel notches, 1-15 (default 5)."},
            },
            "required": ["direction"],
        },
    },
    {
        "name": "type_text",
        "description": (
            "Enter text into whatever is focused (it is pasted in one go). ALWAYS put the COMPLETE text - "
            "every line, with newlines and indentation - in ONE call; never split text across several calls, "
            "split calls are rejected. For writing a coding solution into an editor on screen, use "
            "write_code_on_screen instead."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "text": {"type": "STRING"},
                "replace_all": {"type": "BOOLEAN", "description": "Select everything in the focused field first (ctrl+a) so the text replaces it."},
                "press_enter": {"type": "BOOLEAN", "description": "Press Enter after the text."},
            },
            "required": ["text"],
        },
    },
    {
        "name": "press_keys",
        "description": (
            "Press a key or shortcut, e.g. 'enter', 'esc', 'ctrl+c', 'alt+tab', 'win', 'ctrl+shift+t', "
            "'pagedown', 'f5', 'volumeup'."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {"keys": {"type": "STRING"}},
            "required": ["keys"],
        },
    },
    {
        "name": "open_app",
        "description": (
            "Instantly launch an installed app by name (e.g. 'chrome', 'notepad', 'spotify', "
            "'discord', 'code', 'terminal'). Executes in <1s."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {"name": {"type": "STRING"}},
            "required": ["name"],
        },
    },
    {
        "name": "open_url",
        "description": (
            "Instantly (<1s) open a website URL or run a fast search on Google, YouTube, Wikipedia, "
            "GitHub, Reddit, or Maps in the user's default browser."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "url_or_search": {"type": "STRING", "description": "Website URL or search query."},
                "site": {
                    "type": "STRING",
                    "enum": ["auto", "google", "youtube", "wikipedia", "github", "reddit", "maps"],
                    "description": "Optional target site for search queries (default: auto).",
                },
            },
            "required": ["url_or_search"],
        },
    },
    {
        "name": "media_control",
        "description": "Instantly send a system media or volume key (play/pause, next, prev, stop, volume_up, volume_down, mute).",
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "action": {
                    "type": "STRING",
                    "enum": ["play_pause", "next", "prev", "stop", "volume_up", "volume_down", "mute"],
                }
            },
            "required": ["action"],
        },
    },
    {
        "name": "focus_window",
        "description": "Bring an open non-sensitive desktop window to the front by partial title match (e.g. 'Chrome', 'Code', 'Spotify').",
        "parameters": {
            "type": "OBJECT",
            "properties": {"title": {"type": "STRING", "description": "Substring of the window title to focus."}},
            "required": ["title"],
        },
    },
    {
        "name": "list_windows",
        "description": "List visible non-sensitive desktop window titles so you can see what apps are currently open.",
        "parameters": {"type": "OBJECT", "properties": {}},
    },
    {
        "name": "paste_text",
        "description": (
            "Paste multi-line text or code cleanly via the clipboard into the currently focused editor, "
            "prompt box, or notebook cell (can optionally press 'shift+enter' or 'ctrl+enter' afterwards "
            "to run the cell)."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "text": {"type": "STRING", "description": "Complete text or code block to paste."},
                "replace_all": {"type": "BOOLEAN", "description": "Select all (ctrl+a) before pasting."},
                "press_enter": {"type": "BOOLEAN", "description": "Press Enter after pasting."},
                "submit_keys": {
                    "type": "STRING",
                    "description": "Optional key chord to press after pasting (e.g. 'shift+enter' to run a Kaggle/Jupyter cell).",
                },
            },
            "required": ["text"],
        },
    },
    {
        "name": "wait",
        "description": "Pause briefly (1-30 seconds) while a web page, build, download, or notebook cell runs.",
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "seconds": {"type": "NUMBER", "description": "Seconds to wait (0.5 to 30, default 3)."},
            },
        },
    },
    {
        "name": "screenshot",
        "description": (
            "Capture a screenshot of the user's primary monitor so you can inspect visual state, buttons, "
            "click coordinates (0-1000 grid), or notebook/program output."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "max_width": {"type": "INTEGER", "description": "Max image width in pixels (384-1280, default 1024)."},
            },
        },
    },
]


# ----------------------------------------------------------------------
# Low-level Windows input
# ----------------------------------------------------------------------
if IS_WIN:
    from ctypes import wintypes

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    ULONG_PTR = ctypes.c_size_t

    class MOUSEINPUT(ctypes.Structure):
        _fields_ = [
            ("dx", wintypes.LONG),
            ("dy", wintypes.LONG),
            ("mouseData", wintypes.DWORD),
            ("dwFlags", wintypes.DWORD),
            ("time", wintypes.DWORD),
            ("dwExtraInfo", ULONG_PTR),
        ]

    class KEYBDINPUT(ctypes.Structure):
        _fields_ = [
            ("wVk", wintypes.WORD),
            ("wScan", wintypes.WORD),
            ("dwFlags", wintypes.DWORD),
            ("time", wintypes.DWORD),
            ("dwExtraInfo", ULONG_PTR),
        ]

    class HARDWAREINPUT(ctypes.Structure):
        _fields_ = [("uMsg", wintypes.DWORD), ("wParamL", wintypes.WORD), ("wParamH", wintypes.WORD)]

    class _INPUTUNION(ctypes.Union):
        _fields_ = [("mi", MOUSEINPUT), ("ki", KEYBDINPUT), ("hi", HARDWAREINPUT)]

    class INPUT(ctypes.Structure):
        _fields_ = [("type", wintypes.DWORD), ("u", _INPUTUNION)]

    INPUT_MOUSE, INPUT_KEYBOARD = 0, 1
    KEYEVENTF_EXTENDEDKEY, KEYEVENTF_KEYUP, KEYEVENTF_UNICODE = 0x1, 0x2, 0x4
    MOUSE_FLAGS = {
        "left": (0x0002, 0x0004),
        "right": (0x0008, 0x0010),
        "middle": (0x0020, 0x0040),
    }
    MOUSEEVENTF_WHEEL = 0x0800

    def _send(*inputs: "INPUT") -> None:
        arr = (INPUT * len(inputs))(*inputs)
        user32.SendInput(len(inputs), arr, ctypes.sizeof(INPUT))

    def _key_input(vk: int, up: bool) -> "INPUT":
        flags = KEYEVENTF_KEYUP if up else 0
        if vk in _EXTENDED:
            flags |= KEYEVENTF_EXTENDEDKEY
        return INPUT(type=INPUT_KEYBOARD, u=_INPUTUNION(ki=KEYBDINPUT(vk, 0, flags, 0, 0)))

    def _unicode_input(code_unit: int, up: bool) -> "INPUT":
        flags = KEYEVENTF_UNICODE | (KEYEVENTF_KEYUP if up else 0)
        return INPUT(type=INPUT_KEYBOARD, u=_INPUTUNION(ki=KEYBDINPUT(0, code_unit, flags, 0, 0)))

    def _mouse_input(flags: int, data: int = 0) -> "INPUT":
        return INPUT(type=INPUT_MOUSE, u=_INPUTUNION(mi=MOUSEINPUT(0, 0, data & 0xFFFFFFFF, flags, 0, 0)))

if IS_WIN:
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.GlobalAlloc.argtypes = [wintypes.UINT, ctypes.c_size_t]
    kernel32.GlobalAlloc.restype = wintypes.HGLOBAL
    kernel32.GlobalLock.argtypes = [wintypes.HGLOBAL]
    kernel32.GlobalLock.restype = ctypes.c_void_p
    kernel32.GlobalUnlock.argtypes = [wintypes.HGLOBAL]
    user32.OpenClipboard.argtypes = [wintypes.HWND]
    user32.SetClipboardData.argtypes = [wintypes.UINT, wintypes.HANDLE]
    user32.SetClipboardData.restype = wintypes.HANDLE
    user32.GetClipboardData.argtypes = [wintypes.UINT]
    user32.GetClipboardData.restype = wintypes.HANDLE
    CF_UNICODETEXT, GMEM_MOVEABLE = 13, 0x0002

    def _open_clipboard() -> None:
        for _ in range(20):
            if user32.OpenClipboard(None):
                return
            time.sleep(0.02)
        raise OSError("clipboard is busy")

    def get_clipboard() -> str | None:
        _open_clipboard()
        try:
            h = user32.GetClipboardData(CF_UNICODETEXT)
            if not h:
                return None
            ptr = kernel32.GlobalLock(h)
            try:
                return ctypes.wstring_at(ptr)
            finally:
                kernel32.GlobalUnlock(h)
        finally:
            user32.CloseClipboard()

    def set_clipboard(text: str) -> None:
        data = (text + "\0").encode("utf-16-le")
        _open_clipboard()
        try:
            user32.EmptyClipboard()
            h = kernel32.GlobalAlloc(GMEM_MOVEABLE, len(data))
            ptr = kernel32.GlobalLock(h)
            ctypes.memmove(ptr, data, len(data))
            kernel32.GlobalUnlock(h)
            if not user32.SetClipboardData(CF_UNICODETEXT, h):
                raise OSError("SetClipboardData failed")
        finally:
            user32.CloseClipboard()

_VK = {
    "backspace": 0x08, "tab": 0x09, "enter": 0x0D, "return": 0x0D, "shift": 0x10, "ctrl": 0x11,
    "control": 0x11, "alt": 0x12, "pause": 0x13, "capslock": 0x14, "esc": 0x1B, "escape": 0x1B,
    "space": 0x20, "pageup": 0x21, "pagedown": 0x22, "end": 0x23, "home": 0x24, "left": 0x25,
    "up": 0x26, "right": 0x27, "down": 0x28, "printscreen": 0x2C, "insert": 0x2D, "delete": 0x2E,
    "del": 0x2E, "win": 0x5B, "windows": 0x5B, "meta": 0x5B, "cmd": 0x5B, "menu": 0x5D,
    "volumemute": 0xAD, "volumedown": 0xAE, "volumeup": 0xAF, "nexttrack": 0xB0, "medianext": 0xB0,
    "prevtrack": 0xB1, "mediaprev": 0xB1, "mediastop": 0xB2, "playpause": 0xB3, "mediaplaypause": 0xB3, "mediaplay": 0xB3,
    ";": 0xBA, "=": 0xBB, ",": 0xBC, "-": 0xBD, ".": 0xBE, "/": 0xBF, "`": 0xC0,
    "[": 0xDB, "\\": 0xDC, "]": 0xDD, "'": 0xDE,
}
_VK.update({f"f{i}": 0x6F + i for i in range(1, 25)})
_EXTENDED = {0x21, 0x22, 0x23, 0x24, 0x25, 0x26, 0x27, 0x28, 0x2D, 0x2E, 0x5B, 0x5D}


def _vk_for(name: str) -> int | None:
    n = name.strip().lower()
    if n in _VK:
        return _VK[n]
    if len(n) == 1 and (n.isalpha() or n.isdigit()):
        return ord(n.upper())
    return None


def _enum_visible_windows() -> list[tuple[int, str]]:
    """Return [(hwnd, title), ...] for non-empty visible top-level windows (Windows only)."""
    if not IS_WIN:
        return []
    found: list[tuple[int, str]] = []
    seen_titles: set[str] = set()
    enum_proc_t = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    def _cb(hwnd: int, _lparam: int) -> bool:
        if not user32.IsWindowVisible(hwnd):
            return True
        length = user32.GetWindowTextLengthW(hwnd)
        if length <= 0:
            return True
        buf = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(hwnd, buf, length + 1)
        title = buf.value.strip()
        if not title or title in seen_titles or is_sensitive_window(title):
            return True
        seen_titles.add(title)
        found.append((int(hwnd), title))
        return len(found) < 40

    proc = enum_proc_t(_cb)
    user32.EnumWindows(proc, 0)
    return found


def list_visible_windows() -> list[str]:
    """List visible non-sensitive desktop window titles."""
    return [title for _hwnd, title in _enum_visible_windows()]


def focus_window_by_title(title_query: str) -> str:
    """Bring the first matching non-sensitive window to the foreground (Windows only)."""
    if not IS_WIN:
        raise RuntimeError("focus_window is only supported on Windows.")
    query = (title_query or "").strip()
    if not query:
        raise ValueError("Window title query must not be empty.")
    low_q = query.lower()
    for hwnd, title in _enum_visible_windows():
        if low_q in title.lower():
            if is_sensitive_window(title) or "phoebe" in title.lower() or "sillycompanion" in title.lower():
                raise PermissionError("Target window is sensitive or SillyCompanion itself; refusing to focus.")
            if user32.IsIconic(hwnd):
                user32.ShowWindow(hwnd, 9)  # SW_RESTORE
            user32.SetForegroundWindow(hwnd)
            return f"focused window '{title}'"
    raise ValueError(f"No visible window matching '{query}'")


# ----------------------------------------------------------------------
# Controller
# ----------------------------------------------------------------------
class PcController:
    """Executes Phoebe's tool calls. Thread-safe enough for one caller at a time."""

    def __init__(self) -> None:
        self.enabled = True
        self._last_text_at = 0.0
        self._lock = __import__("threading").Lock()

    # -- geometry ------------------------------------------------------
    @staticmethod
    def _monitor() -> dict[str, int]:
        import mss

        with mss.mss() as sct:
            return dict(sct.monitors[1] if len(sct.monitors) > 1 else sct.monitors[0])

    def _to_px(self, x: Any, y: Any) -> tuple[int, int]:
        m = self._monitor()
        fx = max(0.0, min(1000.0, float(x))) / 1000.0
        fy = max(0.0, min(1000.0, float(y))) / 1000.0
        px = m["left"] + int(round(fx * (m["width"] - 1)))
        py = m["top"] + int(round(fy * (m["height"] - 1)))
        return px, py

    # -- dispatch ------------------------------------------------------
    def run(self, name: str, args: dict[str, Any]) -> dict[str, Any]:
        if not self.enabled:
            return {"ok": False, "error": "The user has PC control switched off. Ask them to enable it."}
        if not IS_WIN and name not in ("open_url", "open_app", "list_windows"):
            return {"ok": False, "error": "PC control is only supported on Windows."}
        if IS_WIN and name not in WINDOW_INDEPENDENT_TOOLS:
            title = get_active_window_title()
            if is_sensitive_window(title):
                return {"ok": False, "error": "A sensitive window (passwords/banking/login) is focused; refusing."}
        fn = getattr(self, f"_do_{name}", None)
        if fn is None:
            return {"ok": False, "error": f"Unknown tool {name}"}
        if name == "type_text" and time.monotonic() - self._last_text_at < 2.5:
            return {
                "ok": False,
                "error": "Rejected: you sent text in several pieces. Send the COMPLETE text (all lines) in ONE "
                "type_text call with replace_all=true, or use write_code_on_screen for code.",
            }
        try:
            with self._lock:  # never let two actions run at the same time
                result = fn(**(args or {}))
            if name == "type_text":
                self._last_text_at = time.monotonic()
            logger.info("PC tool %s completed", name)
            return {"ok": True, "result": result}
        except Exception as exc:
            logger.warning("PC tool %s failed: %s", name, exc)
            return {"ok": False, "error": str(exc)}

    # -- actions -------------------------------------------------------
    def _do_move_mouse(self, x: Any, y: Any) -> str:
        px, py = self._to_px(x, y)
        user32.SetCursorPos(px, py)
        return f"pointer at ({x},{y})"

    def _do_click(self, x: Any, y: Any, button: str = "left", double: bool = False) -> str:
        px, py = self._to_px(x, y)
        user32.SetCursorPos(px, py)
        time.sleep(0.04)
        down, up = MOUSE_FLAGS.get(button, MOUSE_FLAGS["left"])
        for _ in range(2 if double else 1):
            _send(_mouse_input(down), _mouse_input(up))
            time.sleep(0.06)
        return f"{'double-' if double else ''}{button}-clicked ({x},{y})"

    def _do_scroll(self, direction: str = "down", amount: int = 5, x: Any = None, y: Any = None) -> str:
        if x is not None and y is not None:
            user32.SetCursorPos(*self._to_px(x, y))
        notches = max(1, min(15, int(amount or 5)))
        delta = 120 if direction == "up" else -120
        for _ in range(notches):
            _send(_mouse_input(MOUSEEVENTF_WHEEL, delta))
            time.sleep(0.02)
        return f"scrolled {direction} {notches}"

    def _do_type_text(self, text: str, press_enter: bool = False, replace_all: bool = False) -> str:
        return self.paste_text(text or "", replace_all=replace_all, press_enter=press_enter)

    def _do_paste_text(
        self,
        text: str,
        replace_all: bool = False,
        press_enter: bool = False,
        submit_keys: str = "",
    ) -> str:
        out = self.paste_text(text or "", replace_all=bool(replace_all), press_enter=bool(press_enter))
        chord = (submit_keys or "").strip()
        if chord and not (press_enter and chord.lower() == "enter"):
            time.sleep(0.08)
            self._do_press_keys(chord)
            return f"{out} and pressed {chord}"
        return out

    def _do_wait(self, seconds: float = 3.0) -> str:
        sec = max(0.5, min(30.0, float(seconds if seconds is not None else 3.0)))
        time.sleep(sec)
        return f"waited {sec:.1f}s"

    def paste_text(self, text: str, replace_all: bool = False, press_enter: bool = False) -> str:
        """Insert text via the clipboard in one go (editors can't auto-indent/auto-close it)."""
        try:
            old = get_clipboard()
        except OSError:
            old = None
        if replace_all:
            self._do_press_keys("ctrl+a")
            time.sleep(0.05)
        set_clipboard(text)
        time.sleep(0.05)
        self._do_press_keys("ctrl+v")
        time.sleep(0.25)
        if press_enter:
            _send(_key_input(0x0D, False), _key_input(0x0D, True))
        if old is not None:
            time.sleep(0.2)
            try:
                set_clipboard(old)  # give the user their clipboard back
            except OSError:
                pass
        return f"pasted {len(text)} chars{' (replaced existing text)' if replace_all else ''}"

    def _type_keys(self, text: str, press_enter: bool = False) -> str:
        """Fallback: real keystrokes (for fields that block paste)."""
        data = (text or "").encode("utf-16-le")
        for i in range(0, len(data), 2):
            cu = int.from_bytes(data[i : i + 2], "little")
            if cu == 0x0A:  # newline -> Enter
                _send(_key_input(0x0D, False), _key_input(0x0D, True))
            else:
                _send(_unicode_input(cu, False), _unicode_input(cu, True))
            time.sleep(0.006)
        if press_enter:
            time.sleep(0.05)
            _send(_key_input(0x0D, False), _key_input(0x0D, True))
        return f"typed {len(text or '')} chars"

    def _do_press_keys(self, keys: str) -> str:
        parts = [p for p in (keys or "").replace(" ", "").split("+") if p]
        vks = []
        for p in parts:
            vk = _vk_for(p)
            if vk is None:
                raise ValueError(f"unknown key '{p}'")
            vks.append(vk)
        if not vks:
            raise ValueError("no keys given")
        _send(*[_key_input(v, False) for v in vks])
        time.sleep(0.03)
        _send(*[_key_input(v, True) for v in reversed(vks)])
        return f"pressed {keys}"

    def _start_menu_open(self, name: str) -> str:
        self._do_press_keys("win")
        time.sleep(0.6)
        self._type_keys(name)
        time.sleep(0.9)
        self._do_press_keys("enter")
        return f"launched '{name}' via Start search"

    def _do_open_app(self, name: str) -> str:
        return launch_app_fast(name, fallback_start_menu=self._start_menu_open)

    def _do_open_url(self, url_or_search: str, site: str = "auto") -> str:
        target = build_target_url(url_or_search, site)
        if not webbrowser.open(target):
            raise RuntimeError("The default browser could not be opened.")
        return f"opened {target}"

    def _do_media_control(self, action: str) -> str:
        key = _MEDIA_ACTION_KEYS.get((action or "").strip().lower())
        if not key:
            raise ValueError(f"Unknown media action '{action}'")
        return self._do_press_keys(key)

    def _do_list_windows(self) -> str:
        titles = list_visible_windows()
        return "\n".join(titles) or "(no visible windows)"

    def _do_focus_window(self, title: str) -> str:
        return focus_window_by_title(title)


__all__ = [
    "PcController",
    "TOOL_DECLARATIONS",
    "WINDOW_INDEPENDENT_TOOLS",
    "build_target_url",
    "focus_window_by_title",
    "launch_app_fast",
    "list_visible_windows",
]
