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
import sys
import time
import webbrowser
from typing import Any

from .context_watcher import get_active_window_title, is_sensitive_window

logger = logging.getLogger("phoebe.pc")

IS_WIN = sys.platform.startswith("win")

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
        "description": "Open an installed app by name using the Start menu search (e.g. 'notepad', 'spotify', 'discord').",
        "parameters": {
            "type": "OBJECT",
            "properties": {"name": {"type": "STRING"}},
            "required": ["name"],
        },
    },
    {
        "name": "open_url",
        "description": "Open a website in the user's default browser, or search the web if given plain words.",
        "parameters": {
            "type": "OBJECT",
            "properties": {"url_or_search": {"type": "STRING"}},
            "required": ["url_or_search"],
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
    "volumemute": 0xAD, "volumedown": 0xAE, "volumeup": 0xAF, "nexttrack": 0xB0,
    "prevtrack": 0xB1, "playpause": 0xB3, "mediaplay": 0xB3,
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
        if not IS_WIN:
            return {"ok": False, "error": "PC control is only supported on Windows."}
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

    def _do_open_app(self, name: str) -> str:
        self._do_press_keys("win")
        time.sleep(0.6)
        self._type_keys(name)
        time.sleep(0.9)
        self._do_press_keys("enter")
        return f"launched '{name}' via Start search"

    def _do_open_url(self, url_or_search: str) -> str:
        target = (url_or_search or "").strip()
        if not target:
            raise ValueError("empty url")
        if " " in target or "." not in target:
            from urllib.parse import quote_plus

            target = "https://www.google.com/search?q=" + quote_plus(target)
        elif not target.startswith(("http://", "https://")):
            target = "https://" + target
        webbrowser.open(target)
        return f"opened {target}"


__all__ = ["PcController", "TOOL_DECLARATIONS"]
