"""Background "eyes" for Phoebe: detailed, general-purpose screen understanding.

The live voice model only sees small, low-detail video frames, so on its own it
guesses from window titles. This analyst grabs a full-resolution screenshot and
asks a stronger vision model (Gemini Flash) what is actually on screen:

* continuous notes - whenever the screen meaningfully changes (or you start
  talking) it writes a compact description that goes into Phoebe's live context
  silently, so she already knows what you're looking at
* recognition - it names specific things it recognises (characters, franchises,
  games, people, memes, brands, products, songs, sites), not just "a cartoon"
* known references - every image in ``assets/known/`` is a labelled reference
  (the file name is the label), so you can teach it any character or thing; the
  companion's own art is in there so she recognises herself
* conversation context - the last few lines of your conversation are included so
  descriptions focus on what you're actually talking about
* ``ask(question)`` - an on-demand, detailed look used by Phoebe's
  ``look_at_screen`` tool when you ask about something specific
"""

from __future__ import annotations

import io
import json
import logging
import re
import threading
import time
from collections import deque
from pathlib import Path
from typing import Any, Callable

import numpy as np
from PIL import Image

from .context_watcher import compute_frame_diff, get_active_window_title, is_sensitive_window

logger = logging.getLogger("phoebe.analyst")

# cheap + fast for the continuous notes, stronger first for on-demand questions
NOTE_MODELS = ("gemini-3.5-flash-lite", "gemini-3.5-flash", "gemini-3.8-flash", "gemini-2.5-flash")
ASK_MODELS = ("gemini-3.8-flash", "gemini-3.5-flash", "gemini-3.5-flash-lite", "gemini-2.5-flash")

KNOWN_DIR = Path(__file__).resolve().parent / "assets" / "known"
IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp"}

LOOK_TOOL = {
    "name": "look_at_screen",
    "description": (
        "Take a sharp, full-resolution look at the user's screen and get a detailed answer to a "
        "specific question (read small text, identify a character/person/game/meme/product, explain "
        "a video, image, chart, error or problem). Use it whenever they ask about something on "
        "screen and you are not completely sure from the live feed."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {"question": {"type": "STRING", "description": "What to find out about the screen."}},
        "required": ["question"],
    },
}

CODE_TOOL = {
    "name": "write_code_on_screen",
    "description": (
        "Solve the coding task visible on the user's screen (LeetCode, freeCodeCamp, HackerRank, an editor...) "
        "with a strong model and paste the COMPLETE solution into the code editor in one go, replacing what's "
        "there. Use this whenever they ask you to code/solve/fix something on screen. Optionally add extra "
        "instructions (language, approach, what to fix)."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {"instructions": {"type": "STRING", "description": "Optional extra requirements."}},
    },
}

CODE_TASK = """Task: {instructions}
Look at the coding problem/exercise and the code editor on the user's screen. Write the COMPLETE, correct code
that should be in the editor so it passes: keep the starter code's class/function names, signature and language
exactly; for step-by-step exercises (e.g. freeCodeCamp) follow the step's instructions literally and include the
rest of the existing editor code unchanged. Reply with ONLY a JSON object:
{{
  "language": "the editor's language",
  "code": "the full editor contents, with real newlines and indentation",
  "editor_x": 0-1000 horizontal position of a point INSIDE the code editor's text area (not the gutter),
  "editor_y": 0-1000 vertical position of that point,
  "explanation": "one or two plain sentences on the approach"
}}"""

GUIDE = """You are the eyes of a desktop AI companion called Phoebe Chubby. You see a full screenshot of the user's screen.
Active window title: "{title}".
Recent conversation between the user and Phoebe (most recent last):
{conversation}
{references}
Recognition rules: name specific things you recognise - characters (and which franchise), games, people, memes,
brands/products, songs, websites, programming languages/tools - instead of generic words like "a cartoon girl".
If something on screen matches one of the labelled reference images, use that label and say so explicitly
(e.g. "Phoebe Chubby herself appears in the video"). Say "probably" when unsure; never invent text you cannot read.
For videos or images, describe the scene, who/what is in it and what is happening."""

NOTE_TASK = """Previous description (may be outdated): "{previous}"

Reply with ONLY a JSON object:
{{
  "summary": "3-6 dense sentences: app/site, what content is shown, the specific things/characters/people you recognise by name, the important visible text quoted exactly, and what the user seems to be doing - prioritise whatever relates to the recent conversation",
  "changed": "one short sentence on what changed versus the previous description, or 'nothing new'",
  "interesting": true or false - true only if something new is happening that a witty friend would want to comment on,
  "hint": "if interesting, a short note on what is funny/notable about it; else empty"
}}"""

ASK_TASK = """Question from Phoebe: "{question}"
Answer it thoroughly but compactly (up to ~8 sentences): be specific, name what you recognise, quote relevant
visible text exactly, and if it's a problem/question on screen, also give the actual answer or solution. Write plain prose (no markdown, bullets or asterisks)."""


class ScreenAnalyst:
    """Calls ``on_note(summary, changed, interesting, hint)`` from a background thread."""

    def __init__(
        self,
        api_key: str,
        on_note: Callable[[str, str, bool, str], None],
        min_interval: float = 10.0,
        check_interval: float = 2.0,
        change_threshold: float = 0.03,
        refresh_after: float = 90.0,
    ) -> None:
        self._api_key = api_key
        self._on_note = on_note
        self._min_interval = min_interval
        self._check_interval = check_interval
        self._threshold = change_threshold
        self._refresh_after = refresh_after
        self._paused = False
        self._now = threading.Event()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._client: Any = None
        self._client_lock = threading.Lock()
        self._model_pref: dict[tuple[str, ...], int] = {}
        self._conversation: deque[str] = deque(maxlen=10)
        self._conv_lock = threading.Lock()
        self._refs: list[tuple[str, bytes]] | None = None
        self._refs_mtime = -1.0
        self.last_summary = ""

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------
    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, name="PhoebeScreenAnalyst", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self._now.set()
        if self._thread is not None and self._thread.is_alive():
            self._thread.join(timeout=3.0)

    def set_paused(self, paused: bool) -> None:
        self._paused = paused

    @property
    def paused(self) -> bool:
        return self._paused

    def request_now(self) -> None:
        """Analyse as soon as possible (e.g. the user just started talking)."""
        self._now.set()

    def add_conversation(self, speaker: str, text: str) -> None:
        clean = re.sub(r"\s+", " ", text or "").strip()
        if clean:
            with self._conv_lock:
                self._conversation.append(f"{speaker}: {clean[:300]}")

    def ask(self, question: str) -> dict[str, Any]:
        """Blocking, detailed look at the screen to answer one question (tool call)."""
        if self._paused:
            return {"ok": False, "error": "The user has the blindfold on; you can't see the screen right now."}
        title = get_active_window_title()
        if is_sensitive_window(title):
            return {"ok": False, "error": "A sensitive window (passwords/banking/login) is open; not looking."}
        img = _grab()
        if img is None:
            return {"ok": False, "error": "Could not capture the screen."}
        prompt = self._guide(title) + "\n\n" + ASK_TASK.format(question=question or "What is on screen?")
        text = self._generate(ASK_MODELS, img, prompt, json_mode=False, max_side=2560)
        if not text:
            return {"ok": False, "error": "The vision model is unavailable right now."}
        logger.info("look_at_screen(%s) -> %s", question, text[:200])
        return {"ok": True, "answer": text.strip()}

    def write_code(self, instructions: str) -> dict[str, Any]:
        """Blocking: read the coding task on screen and produce the full editor contents + where to click."""
        if self._paused:
            return {"ok": False, "error": "The blindfold is on; you can't see the screen."}
        title = get_active_window_title()
        if is_sensitive_window(title):
            return {"ok": False, "error": "A sensitive window is open; not looking."}
        img = _grab()
        if img is None:
            return {"ok": False, "error": "Could not capture the screen."}
        prompt = self._guide(title) + "\n\n" + CODE_TASK.format(
            instructions=instructions or "Solve the problem shown on screen."
        )
        text = self._generate(ASK_MODELS, img, prompt, json_mode=True, max_side=2560)
        if not text:
            return {"ok": False, "error": "The vision model is unavailable right now (quota/overload)."}
        m = re.search(r"\{.*\}", text, re.S)
        try:
            data = json.loads(m.group(0) if m else text)
            code = str(data["code"]).replace("\r\n", "\n")
            x, y = int(data["editor_x"]), int(data["editor_y"])
        except (ValueError, KeyError, TypeError, AttributeError):
            return {"ok": False, "error": "Couldn't get a clean solution from the vision model; try again."}
        if not code.strip():
            return {"ok": False, "error": "The vision model returned empty code."}
        logger.info("write_code: %d lines of %s, editor at (%d,%d)", code.count("\n") + 1, data.get("language"), x, y)
        return {
            "ok": True,
            "code": code,
            "editor_x": max(0, min(1000, x)),
            "editor_y": max(0, min(1000, y)),
            "language": str(data.get("language") or ""),
            "explanation": str(data.get("explanation") or ""),
        }

    # ------------------------------------------------------------------
    # Internals
    # ------------------------------------------------------------------
    def _get_client(self) -> Any:
        with self._client_lock:
            if self._client is None:
                from google import genai

                self._client = genai.Client(api_key=self._api_key)
            return self._client

    def _conversation_text(self) -> str:
        with self._conv_lock:
            lines = list(self._conversation)
        return "\n".join(lines[-8:]) if lines else "(nothing yet)"

    def _load_refs(self) -> list[tuple[str, bytes]]:
        """Labelled reference images from assets/known (reloaded when the folder changes)."""
        try:
            files = sorted(p for p in KNOWN_DIR.iterdir() if p.suffix.lower() in IMAGE_EXTS)
            mtime = max([KNOWN_DIR.stat().st_mtime] + [p.stat().st_mtime for p in files])
        except OSError:
            return []
        if self._refs is not None and mtime == self._refs_mtime:
            return self._refs
        refs: list[tuple[str, bytes]] = []
        for p in files[:12]:
            try:
                with Image.open(p) as im:
                    im = im.convert("RGB")
                    im.thumbnail((512, 512))
                    buf = io.BytesIO()
                    im.save(buf, format="JPEG", quality=85)
                refs.append((p.stem, buf.getvalue()))
            except Exception as exc:
                logger.debug("Bad reference %s: %s", p, exc)
        self._refs, self._refs_mtime = refs, mtime
        if refs:
            logger.info("Loaded %d known reference image(s): %s", len(refs), ", ".join(n for n, _ in refs))
        return refs

    def _guide(self, title: str) -> str:
        refs = self._load_refs()
        ref_text = ""
        if refs:
            ref_text = (
                "\nLabelled reference images are attached BEFORE the screenshot, in this order: "
                + "; ".join(f'#{i + 1} "{name}"' for i, (name, _) in enumerate(refs))
                + ". The LAST image is the user's screen."
            )
        return GUIDE.format(title=title or "unknown", conversation=self._conversation_text(), references=ref_text)

    def _generate(
        self, models: tuple[str, ...], img: Image.Image, prompt: str, json_mode: bool, max_side: int = 1920
    ) -> str | None:
        from google.genai import types

        shot = img.copy()
        shot.thumbnail((max_side, max_side))
        buf = io.BytesIO()
        shot.save(buf, format="JPEG", quality=82)
        parts: list[Any] = []
        for name, data in self._load_refs():
            parts.append(f'Reference image: "{name}"')
            parts.append(types.Part.from_bytes(data=data, mime_type="image/jpeg"))
        parts.append("The user's screen:")
        parts.append(types.Part.from_bytes(data=buf.getvalue(), mime_type="image/jpeg"))
        parts.append(prompt)
        config: dict[str, Any] = {"temperature": 0.2}
        if json_mode:
            config["response_mime_type"] = "application/json"
        start = self._model_pref.get(models, 0)
        client = self._get_client()
        for attempt in range(len(models)):
            idx = (start + attempt) % len(models)
            try:
                resp = client.models.generate_content(model=models[idx], contents=parts, config=config)
                self._model_pref[models] = idx
                return resp.text or ""
            except Exception as exc:
                logger.info("Vision model %s failed: %s", models[idx], str(exc)[:140])
        return None

    def _loop(self) -> None:
        try:
            import mss  # noqa: F401
            import google.genai  # noqa: F401
        except ImportError as exc:
            logger.warning("Screen analyst disabled: %s", exc)
            return
        prev_small: np.ndarray | None = None
        last_run = 0.0
        backoff_until = 0.0
        while not self._stop.is_set():
            urgent = self._now.wait(self._check_interval)
            self._now.clear()
            if self._stop.is_set():
                break
            now = time.monotonic()
            if self._paused or now < backoff_until:
                continue
            title = get_active_window_title()
            if is_sensitive_window(title):
                continue
            img = _grab()
            if img is None:
                continue
            small = np.asarray(img.resize((160, 90), Image.Resampling.BILINEAR).convert("L"))
            changed = prev_small is None or compute_frame_diff(prev_small, small) >= self._threshold
            since = now - last_run
            due = (changed and since >= self._min_interval) or since >= self._refresh_after
            if urgent:
                due = since >= 3.0
            if not due:
                continue
            prev_small = small
            last_run = now
            prompt = self._guide(title) + "\n\n" + NOTE_TASK.format(previous=self.last_summary[:700] or "none")
            note = _parse(self._generate(NOTE_MODELS, img, prompt, json_mode=True) or "")
            if note is None:
                backoff_until = time.monotonic() + 20.0
                continue
            summary, what_changed, interesting, hint = note
            self.last_summary = summary
            try:
                self._on_note(summary, what_changed, interesting, hint)
            except Exception as exc:
                logger.debug("on_note failed: %s", exc)


def _grab() -> Image.Image | None:
    try:
        import mss

        factory = getattr(mss, "MSS", None) or mss.mss
        with factory() as sct:
            mon = sct.monitors[1] if len(sct.monitors) > 1 else sct.monitors[0]
            raw = sct.grab(mon)
            return Image.frombytes("RGB", raw.size, raw.bgra, "raw", "BGRX")
    except Exception as exc:
        logger.debug("Screen grab failed: %s", exc)
        return None


def _parse(text: str) -> tuple[str, str, bool, str] | None:
    if not text.strip():
        return None
    m = re.search(r"\{.*\}", text, re.S)
    try:
        data = json.loads(m.group(0) if m else text)
    except (ValueError, AttributeError):
        return (text.strip()[:1100], "", False, "")
    summary = str(data.get("summary") or "").strip()
    if not summary:
        return None
    return (
        summary[:1100],
        str(data.get("changed") or "").strip()[:200],
        bool(data.get("interesting")),
        str(data.get("hint") or "").strip()[:200],
    )


__all__ = ["ScreenAnalyst", "LOOK_TOOL", "CODE_TOOL", "KNOWN_DIR"]
