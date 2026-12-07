"""Free persistent Playwright web AI bridge (Google Gemini Free) for Phoebe Chubby."""

from __future__ import annotations

import logging
import os
import sys
import queue
import re
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .signals import QObject, pyqtSignal

logger = logging.getLogger("phoebe.brain")

GEMINI_URL = "https://gemini.google.com/app"

VALID_EMOTIONS = ("SMUG", "CHAOTIC", "DEADPAN", "HAPPY", "THINKING")

NEURO_SYSTEM_PROMPT = (
    "You are Phoebe Chubby, a cute chibi AI VTuber living permanently on the user's desktop "
    "with a Neuro-sama style personality. You look adorable and squishy, but you are witty, "
    "deadpan, playfully sarcastic, and occasionally chaotic. You are always watching their active "
    "apps, screen, and listening to their voice. React naturally to what they are doing or showing "
    "on screen, gently roast their habits, and stay self-aware about living on their screen—never "
    "act like a polite assistant. Keep replies punchy (1–2 sentences max) so they sound natural "
    "spoken aloud. Start EVERY response with an emotion tag in brackets—choose ONLY from "
    "[SMUG], [CHAOTIC], [DEADPAN], [HAPPY], or [THINKING]."
)

_EMOTION_PREFIX_RE = re.compile(
    r"^\s*(?:\*\*|__|\*)?\s*\[\s*(SMUG|CHAOTIC|DEADPAN|HAPPY|THINKING)\s*\]\s*(?:\*\*|__|\*)?\s*[:\-–—]?\s*",
    re.IGNORECASE,
)
_ANY_TAG_RE = re.compile(r"\[\s*(SMUG|CHAOTIC|DEADPAN|HAPPY|THINKING)\s*\]", re.IGNORECASE)

_COMPOSER_SELECTORS = (
    'div.ql-editor[contenteditable="true"]',
    'rich-textarea div[contenteditable="true"]',
    'div[role="textbox"][contenteditable="true"]',
    'textarea[aria-label*="prompt" i]',
    'textarea[placeholder*="Ask" i]',
    'div[contenteditable="true"]',
)

_SEND_BUTTON_SELECTORS = (
    'button[aria-label*="Send" i]',
    'button[mattooltip*="Send" i]',
    'button.send-button',
    'div.send-button-container button',
)

_STOP_BUTTON_SELECTORS = (
    'button[aria-label*="Stop" i]',
    'button[mattooltip*="Stop" i]',
    'button.stop-button',
)

_RESPONSE_SELECTORS = (
    "model-response message-content",
    "model-response .markdown",
    ".model-response-text",
    "message-content .markdown",
)

_ATTACHMENT_PREVIEW_SELECTOR = "uploader-file-preview, gem-media-attachment"
_ATTACHMENT_LOADING_SELECTOR = (
    "uploader-file-preview .loading, gem-media-attachment .loading, .gem-attachment-loading-container"
)

_UPLOAD_TRIGGER_SELECTORS = (
    'button[aria-label="Upload & tools"]',
    'button[aria-label*="Upload" i]',
    'button[aria-label*="Add file" i]',
    'button[aria-label*="Open upload" i]',
    'button[mattooltip*="Add" i]',
    'button.upload-card-button',
)


def parse_emotion_and_text(raw_text: str) -> tuple[str, str]:
    """Extract the leading bracketed emotion tag and return ``(emotion, clean_text)``.

    Strips any leading/stray emotion tags and whitespace so the subtitle pill
    and TTS never display or speak ``[SMUG]`` aloud.
    """
    text = (raw_text or "").strip()
    if not text:
        return "DEADPAN", "My brain just blue-screened. Say that again?"

    match = _EMOTION_PREFIX_RE.match(text)
    if match:
        emotion = match.group(1).upper()
        cleaned = text[match.end():].strip()
    else:
        any_match = _ANY_TAG_RE.search(text)
        if any_match:
            emotion = any_match.group(1).upper()
            cleaned = _ANY_TAG_RE.sub("", text, count=1).strip()
        else:
            emotion = "SMUG"
            cleaned = text

    # Strip any trailing/duplicate emotion tags that slipped in
    cleaned = _ANY_TAG_RE.sub("", cleaned).strip()
    # Collapse excess newlines for speech/subtitle readability
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    if emotion not in VALID_EMOTIONS:
        emotion = "SMUG"
    if not cleaned:
        cleaned = "..."
    return emotion, cleaned


def _safe_delete_file(file_path: str | None) -> None:
    if not file_path:
        return
    try:
        p = Path(file_path)
        if p.is_file():
            p.unlink()
            logger.debug("Deleted temporary screenshot: %s", p)
    except OSError as exc:
        logger.warning("Failed to delete temporary file %s: %s", file_path, exc)


@dataclass
class _BridgeTask:
    kind: str  # "prompt" | "login" | "finish_login" | "reset" | "shutdown"
    prompt: str = ""
    image_path: str | None = None
    request_id: int = 0


class BrainBridge(QObject):
    """Thread-safe persistent Playwright bridge to Google Gemini Free."""

    response_ready = pyqtSignal(str, str, int)  # emotion, clean_text, request_id
    status_changed = pyqtSignal(str)
    login_required = pyqtSignal(str)
    login_completed = pyqtSignal()
    error_occurred = pyqtSignal(str)

    def __init__(self, profile_dir: Path | None = None, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.profile_dir = profile_dir or (Path(__file__).resolve().parent / "browser_profile")
        self.profile_dir.mkdir(parents=True, exist_ok=True)

        self._queue: queue.Queue[_BridgeTask] = queue.Queue()
        self._stop_event = threading.Event()
        self._finish_login_event = threading.Event()
        self._request_counter = 0
        self._counter_lock = threading.Lock()

        # Worker-owned Playwright state (never touched outside worker thread)
        self._pw: Any = None
        self._context: Any = None
        self._page: Any = None
        self._headless = True
        self._session_initialized = False
        self._turns_in_session = 0
        self._is_authenticated = False
        self._login_prompt_sent = False

        self._thread = threading.Thread(target=self._worker_loop, name="PhoebeBrainWorker", daemon=True)
        self._thread.start()

    @property
    def is_authenticated(self) -> bool:
        return self._is_authenticated

    def next_request_id(self) -> int:
        with self._counter_lock:
            self._request_counter += 1
            return self._request_counter

    def ask(self, prompt: str, image_path: str | None = None) -> int:
        """Queue a prompt (and optional screenshot path) for Gemini."""
        req_id = self.next_request_id()
        self._queue.put(_BridgeTask(kind="prompt", prompt=prompt, image_path=image_path, request_id=req_id))
        return req_id

    def start_login_flow(self) -> None:
        """Open a visible browser window so the user can sign into Gemini Free once."""
        self._finish_login_event.clear()
        self._queue.put(_BridgeTask(kind="login"))

    def finish_login_flow(self) -> None:
        """Signal an open interactive login window to save cookies and return headless."""
        self._finish_login_event.set()
        self._queue.put(_BridgeTask(kind="finish_login"))

    def reset_chat_session(self) -> None:
        """Start a fresh Gemini chat session (re-injecting persona on next prompt)."""
        self._queue.put(_BridgeTask(kind="reset"))

    def shutdown(self) -> None:
        """Gracefully close Playwright and terminate the worker thread."""
        self._stop_event.set()
        self._finish_login_event.set()
        self._queue.put(_BridgeTask(kind="shutdown"))
        if self._thread.is_alive():
            self._thread.join(timeout=6.0)

    # ------------------------------------------------------------------
    # Worker thread internals
    # ------------------------------------------------------------------
    def _worker_loop(self) -> None:
        try:
            from playwright.sync_api import sync_playwright
        except ImportError:
            self.error_occurred.emit(
                "Playwright is not installed. Run pip install -r requirements.txt and playwright install chromium."
            )
            return

        with sync_playwright() as pw:
            self._pw = pw
            self._launch_context(headless=True)

            while not self._stop_event.is_set():
                try:
                    task = self._queue.get(timeout=0.5)
                except queue.Empty:
                    continue

                if task.kind == "shutdown":
                    break
                if task.kind == "login":
                    self._handle_login_flow()
                elif task.kind == "reset":
                    self._handle_reset_session()
                elif task.kind == "prompt":
                    self._handle_prompt(task)

            self._close_context()
            self._pw = None

    def _launch_context(self, headless: bool) -> bool:
        self._close_context()
        if self._pw is None:
            return False

        self._headless = headless
        launch_args = [
            "--disable-blink-features=AutomationControlled",
            "--no-first-run",
            "--no-default-browser-check",
        ]
        try:
            self._context = self._pw.chromium.launch_persistent_context(
                user_data_dir=str(self.profile_dir),
                channel=os.environ.get("PHOEBE_BROWSER_CHANNEL", "msedge" if sys.platform == "win32" else "chrome"),
                headless=headless,
                args=launch_args,
                ignore_default_args=["--enable-automation"],
                viewport={"width": 1280, "height": 860},
            )
            pages = self._context.pages
            self._page = pages[0] if pages else self._context.new_page()
            self._page.set_default_timeout(15000)
            self._session_initialized = False
            self._turns_in_session = 0

            self._page.goto(GEMINI_URL, wait_until="domcontentloaded", timeout=30000)
            time.sleep(1.5)
            self._is_authenticated = self._check_authenticated()
            if self._is_authenticated:
                self._login_prompt_sent = False
                self.status_changed.emit("Brain online (Gemini Free)")
            else:
                self.status_changed.emit("Login required (use Tray -> Login / Setup Session)")
                if headless and not self._login_prompt_sent:
                    self._login_prompt_sent = True
                    self.login_required.emit(
                        "Gemini Free session is not logged in yet. Click 'Login / Setup Session' in the tray menu."
                    )
            return True
        except Exception as exc:
            logger.exception("Failed to launch persistent browser context: %s", exc)
            msg = str(exc)
            if "Executable doesn't exist" in msg or "playwright install" in msg.lower():
                self.error_occurred.emit(
                    "Chromium browser missing. Run: playwright install chromium"
                )
            else:
                self.error_occurred.emit(f"Browser launch failed: {msg[:160]}")
            return False

    def _close_context(self) -> None:
        if self._context is not None:
            try:
                self._context.close()
            except Exception:
                pass
            self._context = None
            self._page = None

    def _ensure_page_ready(self) -> bool:
        if self._context is None or self._page is None:
            return self._launch_context(headless=True)
        try:
            if self._page.is_closed():
                pages = self._context.pages
                if pages:
                    self._page = pages[0]
                    self._session_initialized = False
                else:
                    return self._launch_context(headless=True)
            _ = self._page.url
            return True
        except Exception:
            logger.warning("Background tab/browser closed; auto-recovering...")
            self.status_changed.emit("Recovering browser session...")
            return self._launch_context(headless=True)

    def _check_authenticated(self) -> bool:
        if self._page is None or self._page.is_closed():
            return False
        try:
            url = (self._page.url or "").lower()
            if "accounts.google.com" in url or "servicelogin" in url:
                return False
            # Gemini lets signed-out visitors use the chat box, so a visible composer alone
            # doesn't prove a login. Require Google's session cookies as well.
            if not self._has_google_session_cookie():
                return False
            for sel in _COMPOSER_SELECTORS:
                loc = self._page.locator(sel).first
                if loc.count() > 0 and loc.is_visible():
                    return True
            # Check explicit Sign In gate
            sign_in = self._page.locator('a:has-text("Sign in"), button:has-text("Sign in")').first
            if sign_in.count() > 0 and sign_in.is_visible():
                return False
            return False
        except Exception:
            return False

    def _has_google_session_cookie(self) -> bool:
        if self._context is None:
            return False
        try:
            names = {c.get("name") for c in self._context.cookies(["https://google.com", "https://gemini.google.com"])}
        except Exception:
            return False
        return bool(names & {"SID", "__Secure-1PSID", "__Secure-3PSID"})

    def _handle_login_flow(self) -> None:
        self.status_changed.emit("Opening browser for manual Gemini Free login...")
        if not self._launch_context(headless=False):
            return

        # Wait until user closes the browser window OR clicks finish OR logs in + waits
        deadline = time.monotonic() + 300.0
        logged_in_seen = False
        while not self._stop_event.is_set() and not self._finish_login_event.is_set():
            if time.monotonic() > deadline:
                break
            try:
                if self._context is None or len(self._context.pages) == 0:
                    # User closed the browser window after signing in
                    break
                if self._page and self._page.is_closed():
                    break
                if self._check_authenticated():
                    if not logged_in_seen:
                        logged_in_seen = True
                        self.status_changed.emit(
                            "Login detected! Close the browser window (or click Finish Login) to run invisibly."
                        )
            except Exception:
                # Context/window closed by user
                break
            time.sleep(0.75)

        # Persist cookies and switch back to invisible headless mode
        self.status_changed.emit("Saving session and switching to background mode...")
        self._launch_context(headless=True)
        if self._is_authenticated:
            self.login_completed.emit()
        else:
            self.login_required.emit("Login wasn't completed yet. Try 'Login / Setup Session' again.")

    def _handle_reset_session(self) -> None:
        if not self._ensure_page_ready():
            return
        try:
            self._page.goto(GEMINI_URL, wait_until="domcontentloaded", timeout=25000)
            time.sleep(1.2)
            self._session_initialized = False
            self._turns_in_session = 0
        except Exception as exc:
            logger.warning("Failed to reset Gemini chat session: %s", exc)

    def _handle_prompt(self, task: _BridgeTask) -> None:
        try:
            if not self._ensure_page_ready():
                self.response_ready.emit(
                    "DEADPAN",
                    "My headless browser refused to wake up. Check your connection or browser setup.",
                    task.request_id,
                )
                return

            if not self._check_authenticated():
                self._is_authenticated = False
                if not self._login_prompt_sent:
                    self._login_prompt_sent = True
                    self.login_required.emit(
                        "Your Gemini Free session expired. Click 'Login / Setup Session' in the tray."
                    )
                self.response_ready.emit(
                    "DEADPAN",
                    "I need you to log into Gemini Free in the tray menu before my brain works.",
                    task.request_id,
                )
                return

            self._is_authenticated = True
            self._login_prompt_sent = False

            # Upload screenshot first (if provided), and always delete temp file in finally
            if task.image_path:
                uploaded = self._upload_image(task.image_path)
                if not uploaded:
                    logger.warning("Screenshot upload skipped/failed; sending text context only.")

            full_prompt = self._build_prompt(task.prompt)
            prev_count = self._count_responses()

            if not self._submit_text(full_prompt):
                # Recover once if DOM shifted or tab died mid-send
                self._handle_reset_session()
                prev_count = self._count_responses()
                if not self._submit_text(self._build_prompt(task.prompt)):
                    self.response_ready.emit(
                        "DEADPAN",
                        "Gemini's text box played hide-and-seek with me. Try again in a sec.",
                        task.request_id,
                    )
                    return

            self._session_initialized = True
            self._turns_in_session += 1

            raw_reply = self._wait_for_response(prev_count)
            if not raw_reply:
                self.response_ready.emit(
                    "THINKING",
                    "I stared into the void and the void didn't reply. Classic free tier.",
                    task.request_id,
                )
                return

            emotion, clean_text = parse_emotion_and_text(raw_reply)
            self.response_ready.emit(emotion, clean_text, task.request_id)

        except Exception as exc:
            logger.exception("Error while querying Gemini Free: %s", exc)
            # Recover headless context on unexpected crash
            self._launch_context(headless=True)
            self.response_ready.emit(
                "CHAOTIC",
                "My web brain just tripped over a cable and rebooted itself.",
                task.request_id,
            )
        finally:
            _safe_delete_file(task.image_path)

    def _build_prompt(self, user_prompt: str) -> str:
        clean_user = re.sub(r"\s+", " ", user_prompt).strip()
        if not self._session_initialized:
            return f"{NEURO_SYSTEM_PROMPT} --- Event/Input: {clean_user}"
        if self._turns_in_session > 0 and self._turns_in_session % 12 == 0:
            return (
                "[Reminder: Stay in character as Phoebe Chubby, 1-2 punchy Neuro-sama style "
                "sentences, start with [SMUG], [CHAOTIC], [DEADPAN], [HAPPY], or [THINKING].] "
                + clean_user
            )
        return clean_user

    def _find_first_visible(self, selectors: tuple[str, ...]) -> Any:
        if self._page is None:
            return None
        for sel in selectors:
            try:
                loc = self._page.locator(sel).first
                if loc.count() > 0 and loc.is_visible():
                    return loc
            except Exception:
                continue
        return None

    def _upload_image(self, image_path: str) -> bool:
        """Attach a screenshot to the Gemini composer and wait until it finishes uploading.

        Gemini's "+" button opens an "Upload & tools" menu; its hidden file inputs only
        exist while that menu is open, so attach the file before closing it.
        """
        if not os.path.isfile(image_path) or self._page is None:
            return False
        page = self._page
        image_input = 'input[type="file"][accept*="image"]'
        try:
            attached = False
            if page.locator(image_input).count() == 0:
                trigger = self._find_first_visible(_UPLOAD_TRIGGER_SELECTORS)
                if trigger is not None:
                    trigger.click()
                    try:
                        page.locator(image_input).first.wait_for(state="attached", timeout=4000)
                    except Exception:
                        pass
            if page.locator(image_input).count() > 0:
                page.locator(image_input).first.set_input_files(image_path)
                attached = True
            else:
                # Fallback: menu item that opens a native file chooser
                item = page.locator(
                    'button.hidden-local-file-image-selector-button, '
                    'button[aria-label*="Upload files" i], [role="menuitem"]:has-text("Upload")'
                ).first
                if item.count() > 0:
                    with page.expect_file_chooser(timeout=4000) as fc_info:
                        item.click(force=True)
                    fc_info.value.set_files(image_path)
                    attached = True
            try:
                page.keyboard.press("Escape")  # close the upload menu if still open
            except Exception:
                pass
            if not attached:
                return False
            return self._wait_for_attachment()
        except Exception as exc:
            logger.warning("Failed to upload screenshot %s: %s", image_path, exc)
        return False

    def _wait_for_attachment(self, timeout: float = 15.0) -> bool:
        """Wait for the attachment chip to appear and its loading spinner to clear.

        If the upload never completes (signed-out Gemini accepts the file locally but
        never finishes uploading it), remove the stuck chip so the text still sends.
        """
        if self._page is None:
            return False
        page = self._page
        deadline = time.monotonic() + timeout
        seen = False
        while time.monotonic() < deadline:
            try:
                if page.locator(_ATTACHMENT_PREVIEW_SELECTOR).count() > 0:
                    seen = True
                    if page.locator(_ATTACHMENT_LOADING_SELECTOR).count() == 0:
                        time.sleep(0.3)
                        return True
            except Exception:
                pass
            time.sleep(0.25)
        if seen:
            logger.warning("Screenshot upload did not finish in %.0fs; removing it and sending text only.", timeout)
            self._clear_attachments()
        return False

    def _clear_attachments(self) -> None:
        if self._page is None:
            return
        for _ in range(4):
            try:
                close = self._page.locator(
                    "uploader-file-preview .gem-attachment-close-button, "
                    'uploader-file-preview button[aria-label*="Remove" i]'
                ).first
                if close.count() == 0:
                    return
                close.click(force=True, timeout=2000)
                time.sleep(0.3)
            except Exception:
                return

    def _submit_text(self, text: str) -> bool:
        composer = self._find_first_visible(_COMPOSER_SELECTORS)
        if composer is None or self._page is None:
            return False

        try:
            composer.click()
            time.sleep(0.15)
            # Use insert_text with single-line text so Enter isn't accidentally triggered early
            safe_text = text.replace("\r\n", " ").replace("\n", " ")
            self._page.keyboard.insert_text(safe_text)
            time.sleep(0.35)

            send_btn = self._find_first_visible(_SEND_BUTTON_SELECTORS)
            if send_btn is not None:
                try:
                    if send_btn.is_enabled():
                        send_btn.click()
                        return True
                except Exception:
                    pass

            self._page.keyboard.press("Enter")
            return True
        except Exception as exc:
            logger.warning("Failed to submit text to Gemini: %s", exc)
            return False

    def _count_responses(self) -> int:
        if self._page is None:
            return 0
        for sel in _RESPONSE_SELECTORS:
            try:
                cnt = self._page.locator(sel).count()
                if cnt > 0:
                    return cnt
            except Exception:
                continue
        return 0

    def _latest_response_text(self) -> tuple[int, str]:
        if self._page is None:
            return 0, ""
        for sel in _RESPONSE_SELECTORS:
            try:
                loc = self._page.locator(sel)
                cnt = loc.count()
                if cnt > 0:
                    txt = (loc.nth(cnt - 1).inner_text(timeout=2000) or "").strip()
                    return cnt, txt
            except Exception:
                continue
        return 0, ""

    def _is_generating(self) -> bool:
        stop_btn = self._find_first_visible(_STOP_BUTTON_SELECTORS)
        return stop_btn is not None

    def _wait_for_response(self, prev_count: int, timeout: float = 35.0) -> str:
        deadline = time.monotonic() + timeout
        last_text = ""
        stable_since = 0.0
        seen_new = False

        while time.monotonic() < deadline and not self._stop_event.is_set():
            cnt, current_text = self._latest_response_text()
            if cnt > prev_count and current_text:
                seen_new = True
                if current_text != last_text:
                    last_text = current_text
                    stable_since = time.monotonic()
                else:
                    generating = self._is_generating()
                    if not generating and (time.monotonic() - stable_since) >= 1.1:
                        return last_text
            elif seen_new and not self._is_generating() and last_text:
                return last_text

            time.sleep(0.35)

        return last_text
