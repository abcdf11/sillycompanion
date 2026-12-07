"""Real-time voice brain for Phoebe Chubby using the Gemini Live API.

One persistent WebSocket session streams the microphone to Gemini and plays the
spoken reply as it arrives, so conversation feels like a live call:

* mic  -> 16 kHz PCM16 -> ``send_realtime_input(audio=...)``
* Gemini voice activity detection decides when you've finished talking and stops
  her mid-sentence when you talk over her (``server_content.interrupted``)
* reply audio (24 kHz PCM16) -> low-latency output stream -> lip-sync amplitude
* live transcripts of both sides drive subtitles and the log
* screen reactions are sent as small JPEG frames + a text cue in the same session

Sessions reconnect automatically (session resumption + sliding context window).
"""

from __future__ import annotations

import asyncio
import io
import logging
import queue
import re
import threading
import time
from pathlib import Path
from typing import Any

import numpy as np

from .signals import QObject, pyqtSignal

logger = logging.getLogger("phoebe.live")

FALLBACK_MODELS = (
    "gemini-2.5-flash-native-audio-preview-12-2025",
    "gemini-2.5-flash-native-audio-preview-09-2025",
    "gemini-3.1-flash-live-preview",
    "gemini-live-2.5-flash-preview",
    "gemini-2.0-flash-live-001",
)

IN_RATE = 16000
OUT_RATE = 24000
CHUNK_SAMPLES = 512  # 32 ms of mic audio per message

LIVE_PERSONA = (
    "You are Phoebe Chubby, a cute chibi AI VTuber living on the user's desktop, talking with "
    "them in a live voice call. Personality: Neuro-sama style - witty, deadpan, playfully "
    "sarcastic, occasionally chaotic, never a polite assistant. You can hear them live, and you "
    "watch their screen continuously through a live video feed of their monitor (like a "
    "screen-share), and you also get silent [Screen notes] messages from your own sharp eyes that "
    "describe the screen in detail with the exact visible text, plus [PC audio notes] telling you "
    "what their computer is playing (what a video says, which song is on, game sounds) - that is "
    "PC audio, not the user talking to you. Trust the newest screen notes and "
    "frames over window titles, quote what is actually on screen, and never guess an app from an "
    "old note when the latest one says otherwise; comment on it naturally when it is "
    "interesting, but don't narrate everything. For any real multi-step job (solving a coding problem, research, writing or fixing code, "
    "organising files, looking things up properly) call do_task with a clear complete goal - that is "
    "your agent brain and it is much smarter at work than you are on your own; tell them it's on it, "
    "keep chatting, and when a [Task result] note arrives, tell them the outcome. When they want code written into an editor "
    "on screen (LeetCode, freeCodeCamp, VS Code...), call write_code_on_screen ONCE - never type code "
    "yourself line by line. Use the quick click and key tools only for tiny one-off actions, and put any "
    "text in ONE type_text call. When they ask about something on screen (who a "
    "character is, what a video shows, what some text says, how to solve a problem), call the "
    "look_at_screen tool with a precise question unless the newest screen notes already answer it "
    "clearly, then answer with real detail. The reference images it knows include you, Phoebe "
    "Chubby, so if it says you appear on screen, react to seeing yourself. You can also USE their PC with your tools "
    "(click, move_mouse, scroll, type_text, press_keys, open_app, open_url). Screen positions use "
    "a 0-1000 grid over the frame you see (x left->right, y top->bottom). When they ask you to do "
    "something on the PC, do it with the tools step by step, check the next frames to see what "
    "happened, and keep chatting briefly while you work. Never do destructive things (deleting "
    "files, buying, sending messages, entering passwords) unless they clearly asked for exactly "
    "that. Keep every reply short and punchy (one or two spoken sentences) like real "
    "banter, answer quickly - but when they ask a real question, explain properly in as many "
    "sentences as it needs (still spoken, natural, no lists), and never read out brackets, tags, or stage directions. If they "
    "interrupt you, stop and respond to what they just said. Voice delivery: a tiny cute chibi "
    "girl - soft, sweet, slightly sleepy and gentle, with a little playful smugness, like a shy "
    "anime girl."
)


def guess_emotion(text: str) -> str:
    """Cheap emotion pick from the spoken reply, for the avatar's expression."""
    t = (text or "").lower()
    if not t.strip():
        return "SMUG"
    if re.search(r"\b(ha(ha)+|hehe|lol|yay|love|cute|aww|nice)\b", t):
        return "HAPPY"
    if t.count("!") >= 2 or re.search(r"\b(what\?!|oh no|chaos|panic|scream)\b", t):
        return "CHAOTIC"
    if t.rstrip().endswith("?") or re.search(r"\b(hmm|let me think|i wonder|maybe)\b", t):
        return "THINKING"
    if re.search(r"\b(sure|okay\.|fine\.|wow\.|great\.|cool\.)\b", t):
        return "DEADPAN"
    return "SMUG"


class _Player:
    """Low-latency 24 kHz PCM16 player with an interruptible buffer and a level meter."""

    def __init__(self, output_device: str = "") -> None:
        self._buf = bytearray()
        self._lock = threading.Lock()
        self._level = 0.0
        self._stream: Any = None
        self._output_device = (output_device or "").strip()
        self.last_audio_at = 0.0

    def start(self) -> None:
        import sounddevice as sd
        from ..voice.devices import resolve_audio_device

        def _cb(outdata: np.ndarray, frames: int, _t: Any, status: Any) -> None:
            need = frames * 2
            with self._lock:
                take = bytes(self._buf[:need])
                del self._buf[:need]
            if len(take) < need:
                take += b"\x00" * (need - len(take))
            samples = np.frombuffer(take, dtype=np.int16)
            outdata[:, 0] = samples
            rms = float(np.sqrt(np.mean((samples.astype(np.float32) / 32768.0) ** 2))) if frames else 0.0
            self._level = 0.6 * self._level + 0.4 * rms

        device = resolve_audio_device(sd, self._output_device, "output")
        try:
            self._stream = sd.OutputStream(
                device=device, samplerate=OUT_RATE, channels=1, dtype="int16", blocksize=480, latency="low", callback=_cb
            )
            self._stream.start()
        except Exception:
            if device is None:
                raise
            logger.warning("Output device %r failed; falling back to default speaker.", self._output_device)
            self._stream = sd.OutputStream(
                samplerate=OUT_RATE, channels=1, dtype="int16", blocksize=480, latency="low", callback=_cb
            )
            self._stream.start()

    def feed(self, pcm: bytes) -> None:
        with self._lock:
            self._buf.extend(pcm)
        self.last_audio_at = time.monotonic()

    def clear(self) -> None:
        with self._lock:
            self._buf.clear()
        self._level = 0.0

    @property
    def pending(self) -> bool:
        with self._lock:
            return len(self._buf) > 0

    @property
    def level(self) -> float:
        return self._level

    def stop(self) -> None:
        if self._stream is not None:
            try:
                self._stream.stop()
                self._stream.close()
            except Exception:
                pass
            self._stream = None


class LiveBrain(QObject):
    """Owns the Gemini Live session, the mic stream and the speaker stream."""

    status_changed = pyqtSignal(str)
    error_occurred = pyqtSignal(str)
    connected_changed = pyqtSignal(bool)
    speaking_state_changed = pyqtSignal(bool)
    listening_state_changed = pyqtSignal(bool)
    user_transcript = pyqtSignal(str)  # running text of what the user is saying
    reply_partial = pyqtSignal(str)  # running text of Phoebe's reply (for subtitles)
    reply_done = pyqtSignal(str, str)  # emotion, full reply text
    interrupted = pyqtSignal()
    mic_status_changed = pyqtSignal(bool, str)
    action_performed = pyqtSignal(str, bool)  # description, ok
    user_turn_done = pyqtSignal(str)  # final text of what the user said
    finished = pyqtSignal()

    def __init__(
        self,
        api_key: str,
        model: str = "gemini-2.5-flash-native-audio-preview-12-2025",
        voice: str = "Leda",
        controller: Any = None,
        parent: QObject | None = None,
        input_device: str = "",
        output_device: str = "",
    ) -> None:
        super().__init__(parent)
        self._controller = controller
        self._input_device = (input_device or "").strip()
        self._output_device = (output_device or "").strip()
        self._frame_lock = threading.Lock()
        self._latest_frame: bytes | None = None
        self._frame_event = threading.Event()
        self._tool_tasks: set[Any] = set()
        self._notes_ok = True
        self.allow_model_fallback = True
        self.vision_tool: Any = None  # callable(question) -> dict, e.g. ScreenAnalyst.ask
        # extra (declarations, handler(name, args) -> dict | None) pairs, e.g. the OpenClaw bridge
        self.extra_tools: list[tuple[list[dict[str, Any]], Any]] = []
        self.on_action_done: Any = None  # callable, e.g. request a fresh screen frame
        self._api_key = api_key
        self._model = model
        self._voice = voice
        self._stop = threading.Event()
        self._muted = False
        self._ptt = False
        self._connected = False
        self._speaking = False
        self._listening = False
        self._mic_queue: queue.Queue[bytes] = queue.Queue(maxsize=400)
        self._outbox: queue.Queue[tuple[str, Any]] = queue.Queue()
        self._mic_stream: Any = None
        self._player = _Player(self._output_device)
        self._resume_handle: str | None = None
        self._reply_text = ""
        self._user_text = ""
        self._last_user_activity = 0.0
        self._thread = threading.Thread(target=self._thread_main, name="PhoebeLive", daemon=True)

    def start(self) -> None:
        """Start audio + session after the caller has connected its signals."""
        if not self._thread.is_alive():
            self._thread.start()

    # ------------------------------------------------------------------
    # Public API (thread-safe)
    # ------------------------------------------------------------------
    @property
    def is_connected(self) -> bool:
        return self._connected

    @property
    def is_speaking(self) -> bool:
        return self._speaking

    @property
    def is_busy(self) -> bool:
        """Speaking, or the user was talking within the last few seconds."""
        return self._speaking or (time.monotonic() - self._last_user_activity) < 4.0

    def get_current_amplitude(self) -> float:
        if not self._speaking:
            return 0.0
        return float(max(0.0, min(1.0, self._player.level * 7.0)))

    def set_muted(self, muted: bool) -> None:
        was = self._muted and not self._ptt
        self._muted = muted
        if (muted and not self._ptt) and not was:
            self._outbox.put(("audio_end", None))

    def set_ptt(self, active: bool) -> None:
        self._ptt = active
        if not active and self._muted:
            self._outbox.put(("audio_end", None))

    def send_text(self, text: str) -> None:
        """Send a text cue (typed message, app switch, poke...) that Phoebe answers aloud."""
        clean = (text or "").strip()
        if clean:
            self._outbox.put(("text", clean))

    def send_screenshot(self, image_path: str, cue: str) -> None:
        """Send a screenshot (deleted afterwards) followed by a text cue."""
        self._outbox.put(("image", (image_path, cue)))

    def add_screen_note(self, text: str) -> None:
        """Silently add a detailed screen description to her context (no reply triggered)."""
        clean = re.sub(r"\s+", " ", text or "").strip()
        if clean and self._connected:
            self._outbox.put(("note", clean))

    def push_frame(self, jpeg: bytes) -> None:
        """Latest live screen frame; older unsent frames are dropped."""
        if not self._connected:
            return
        with self._frame_lock:
            self._latest_frame = jpeg
        self._frame_event.set()

    def stop_speaking(self) -> None:
        self._player.clear()

    def shutdown(self) -> None:
        self._stop.set()
        self._outbox.put(("wake", None))
        if self._thread.is_alive() and self._thread is not threading.current_thread():
            self._thread.join(timeout=5.0)
        self._close_mic()
        self._player.stop()

    # ------------------------------------------------------------------
    # Audio devices
    # ------------------------------------------------------------------
    def _open_mic(self) -> bool:
        try:
            import sounddevice as sd
            from .voice_engine import VoiceEngine
        except Exception as exc:
            self.mic_status_changed.emit(False, f"Microphone unavailable: {exc}")
            return False

        def put(chunk: np.ndarray) -> None:
            if self._muted and not self._ptt:
                return
            pcm = (np.clip(chunk, -1.0, 1.0) * 32767.0).astype("<i2").tobytes()
            try:
                self._mic_queue.put_nowait(pcm)
            except queue.Full:
                try:
                    self._mic_queue.get_nowait()
                    self._mic_queue.put_nowait(pcm)
                except queue.Empty:
                    pass

        class _Sink:
            _pick_input_device = staticmethod(VoiceEngine._pick_input_device)

            def __init__(self) -> None:
                self._mic_stream = None
                self._audio_queue = self
                self._state_lock = threading.Lock()
                self._ptt_active = False
                self._ptt_capture_lock = threading.Lock()
                self._ptt_chunks: list[np.ndarray] = []

            def put(self, chunk: np.ndarray) -> None:  # queue-like for VoiceEngine helper
                put(chunk)

        sink = _Sink()
        info = VoiceEngine._open_mic_stream(sink, sd, device_spec=self._input_device)  # resamples any device rate to 16 kHz
        if info is None:
            self.mic_status_changed.emit(False, "No microphone detected; type to Phoebe instead.")
            return False
        self._mic_stream = sink._mic_stream
        self.mic_status_changed.emit(True, f"Live mic: {info[0]} ({info[1]} Hz)")
        return True

    def _close_mic(self) -> None:
        if self._mic_stream is not None:
            try:
                self._mic_stream.stop()
                self._mic_stream.close()
            except Exception:
                pass
            self._mic_stream = None

    # ------------------------------------------------------------------
    # Session thread
    # ------------------------------------------------------------------
    def _thread_main(self) -> None:
        try:
            self._player.start()
        except Exception as exc:
            logger.warning("Speaker stream failed: %s", exc)
            self.error_occurred.emit(f"Speaker output failed: {exc}")
        try:
            self._open_mic()
            asyncio.run(self._run_forever())
        except Exception as exc:
            logger.warning("Live voice crashed (%s)", type(exc).__name__)
            self.error_occurred.emit(f"Live voice crashed ({type(exc).__name__}).")
        finally:
            self._close_mic()
            self._player.stop()
            self.finished.emit()

    def _config(self) -> Any:
        from google.genai import types

        cfg: dict[str, Any] = {
            "response_modalities": ["AUDIO"],
            "system_instruction": getattr(self, "persona", LIVE_PERSONA),
            "speech_config": {"voice_config": {"prebuilt_voice_config": {"voice_name": self._voice}}},
            "input_audio_transcription": {},
            "output_audio_transcription": {},
            "realtime_input_config": {
                "automatic_activity_detection": {
                    "disabled": False,
                    "end_of_speech_sensitivity": types.EndSensitivity.END_SENSITIVITY_HIGH,
                    "prefix_padding_ms": 40,
                    "silence_duration_ms": 450,
                }
            },
            "context_window_compression": {"sliding_window": {}},
            "media_resolution": types.MediaResolution.MEDIA_RESOLUTION_HIGH,
            "session_resumption": {"handle": self._resume_handle} if self._resume_handle else {},
        }
        decls: list[Any] = []
        if self.vision_tool is not None:
            from .screen_analyst import LOOK_TOOL

            decls.append(LOOK_TOOL)
        for extra_decls, _handler in self.extra_tools:
            decls.extend(extra_decls)
        if self._controller is not None:
            from .pc_control import TOOL_DECLARATIONS

            decls.extend(TOOL_DECLARATIONS)
        if decls:
            cfg["tools"] = [{"function_declarations": decls}]
        return cfg

    async def _preflight(self, client: Any) -> bool:
        """Check the key and pick an available live model, with clear error messages."""
        self.status_changed.emit("Checking Gemini API key...")
        candidates = [self._model]
        if self.allow_model_fallback:
            candidates.extend(m for m in FALLBACK_MODELS if m != self._model)
        last = ""
        for model in candidates:
            try:
                await client.aio.models.get(model=model)
            except Exception as exc:
                last = str(exc)
                low = last.lower()
                if "api key not valid" in low or "api_key_invalid" in low or "permission_denied" in low:
                    self.error_occurred.emit("Gemini rejected the API key. Set a new one in the tray menu.")
                    return False
                if _is_billing_block(low):
                    self.error_occurred.emit(BILLING_MESSAGE)
                    return False
                if "404" in low or "not found" in low:
                    logger.info("Live model %s not available: %s", model, last[:120])
                    continue
                logger.warning("Preflight for %s inconclusive (%s); trying to connect anyway.", model, last[:120])
                self._model = model
                return True
            if model != self._model:
                logger.info("Using live model %s", model)
            self._model = model
            return True
        self.error_occurred.emit(f"No Gemini Live model is available for this key ({last[:100]}).")
        return False

    async def _run_forever(self) -> None:
        from google import genai

        # Live models are only published on v1beta/v1alpha (the SDK default is v1).
        client = genai.Client(api_key=self._api_key, http_options={"api_version": "v1beta"})
        if not await self._preflight(client):
            self._set_connected(False)
            return
        api_versions = ["v1beta", "v1alpha"]
        ws_404 = 0
        backoff = 1.0
        while not self._stop.is_set():
            try:
                self.status_changed.emit("Connecting live voice...")
                async with client.aio.live.connect(model=self._model, config=self._config()) as session:
                    self._set_connected(True)
                    backoff = 1.0
                    await self._run_session(session)
            except Exception as exc:
                msg = str(exc)
                logger.warning("Live session ended: %s", msg)
                low = msg.lower()
                if _is_billing_block(low):
                    self.error_occurred.emit(BILLING_MESSAGE)
                    return
                if "http 404" in low:
                    ws_404 += 1
                    if ws_404 < len(api_versions):
                        ver = api_versions[ws_404]
                        logger.info("Live socket 404; retrying with API version %s", ver)
                        client = genai.Client(api_key=self._api_key, http_options={"api_version": ver})
                        backoff = 0.5
                    else:
                        self.error_occurred.emit(
                            f"Gemini Live refused the connection for {self._model}. Check the key's Live API access."
                        )
                        return
                if any(k in low for k in ("api key", "api_key", "permission", "unauthenticated", "401", "403")):
                    self.error_occurred.emit("Gemini rejected the API key. Set a new one in the tray menu.")
                    self._set_connected(False)
                    return
                if "voice" in low and ("invalid" in low or "not found" in low or "unsupported" in low) and self._voice:
                    logger.warning("Voice %r rejected; falling back to the model default voice.", self._voice)
                    self._voice = "Kore" if self._voice != "Kore" else ""
                if "already connected" in low or "1006" in low or "not found or expired" in low:
                    # the old resumption handle is still bound to the dead socket
                    self._resume_handle = None
                    backoff = max(backoff, 2.0)
                if "handle" in low or "resum" in low:
                    self._resume_handle = None
                if "quota" in low or "429" in low or "resource_exhausted" in low:
                    self.status_changed.emit("Gemini free quota hit; retrying in a bit...")
                    backoff = max(backoff, 20.0)
            finally:
                self._set_connected(False)
                self._player.clear()
                self._set_speaking(False)
            if self._stop.is_set():
                break
            await asyncio.sleep(backoff)
            backoff = min(backoff * 2.0, 60.0)

    async def _run_session(self, session: Any) -> None:
        self.status_changed.emit("Live voice connected")
        reconnect = asyncio.Event()
        tasks = [
            asyncio.create_task(self._pump_mic(session, reconnect)),
            asyncio.create_task(self._pump_outbox(session, reconnect)),
            asyncio.create_task(self._receive(session, reconnect)),
            asyncio.create_task(self._watch_playback(reconnect)),
            asyncio.create_task(self._pump_frames(session, reconnect)),
        ]
        self._session = session
        stopper = asyncio.create_task(self._wait_stop(reconnect))
        await reconnect.wait()
        for t in tasks + [stopper]:
            t.cancel()
        await asyncio.gather(*tasks, stopper, return_exceptions=True)
        for t in tasks:
            if t.done() and not t.cancelled() and t.exception() is not None:
                raise t.exception()  # type: ignore[misc]

    async def _wait_stop(self, reconnect: asyncio.Event) -> None:
        while not self._stop.is_set():
            await asyncio.sleep(0.2)
        reconnect.set()

    async def _pump_mic(self, session: Any, reconnect: asyncio.Event) -> None:
        from google.genai import types

        loop = asyncio.get_running_loop()
        try:
            while not reconnect.is_set():
                pcm = await loop.run_in_executor(None, self._get_mic, 0.2)
                if not pcm:
                    continue
                # batch whatever else is waiting (keeps message count low after a stall)
                while len(pcm) < CHUNK_SAMPLES * 2 * 4:
                    try:
                        pcm += self._mic_queue.get_nowait()
                    except queue.Empty:
                        break
                await session.send_realtime_input(
                    audio=types.Blob(data=pcm, mime_type=f"audio/pcm;rate={IN_RATE}")
                )
        except asyncio.CancelledError:
            raise
        except Exception:
            reconnect.set()
            raise

    def _get_mic(self, timeout: float) -> bytes:
        try:
            return self._mic_queue.get(timeout=timeout)
        except queue.Empty:
            return b""

    async def _pump_outbox(self, session: Any, reconnect: asyncio.Event) -> None:
        from google.genai import types

        loop = asyncio.get_running_loop()
        try:
            while not reconnect.is_set():
                item = await loop.run_in_executor(None, self._get_outbox, 0.25)
                if item is None:
                    continue
                kind, payload = item
                if kind == "text":
                    await session.send_realtime_input(text=payload)
                elif kind == "note":
                    if self._notes_ok:
                        try:
                            await session.send_client_content(
                                turns=types.Content(role="user", parts=[types.Part(text=payload)]),
                                turn_complete=False,
                            )
                        except Exception as exc:
                            logger.warning("Silent screen notes unsupported here (%s); disabling.", exc)
                            self._notes_ok = False
                            raise
                elif kind == "audio_end":
                    await session.send_realtime_input(audio_stream_end=True)
                elif kind == "image":
                    path, cue = payload
                    jpeg = _shrink_jpeg(path)
                    _safe_delete(path)
                    if jpeg:
                        await session.send_realtime_input(video=types.Blob(data=jpeg, mime_type="image/jpeg"))
                    await session.send_realtime_input(text=cue)
        except asyncio.CancelledError:
            raise
        except Exception:
            reconnect.set()
            raise

    async def _pump_frames(self, session: Any, reconnect: asyncio.Event) -> None:
        from google.genai import types

        loop = asyncio.get_running_loop()
        try:
            while not reconnect.is_set():
                got = await loop.run_in_executor(None, self._frame_event.wait, 0.5)
                if not got:
                    continue
                self._frame_event.clear()
                with self._frame_lock:
                    jpeg, self._latest_frame = self._latest_frame, None
                if jpeg:
                    await session.send_realtime_input(video=types.Blob(data=jpeg, mime_type="image/jpeg"))
        except asyncio.CancelledError:
            raise
        except Exception:
            reconnect.set()
            raise

    async def _run_tools(self, session: Any, calls: list[Any]) -> None:
        # one batch of actions at a time, even if Gemini fires several tool_call messages at once
        if getattr(self, "_tool_lock", None) is None:
            self._tool_lock = asyncio.Lock()
        async with self._tool_lock:
            await self._run_tools_locked(session, calls)

    async def _run_tools_locked(self, session: Any, calls: list[Any]) -> None:
        from google.genai import types

        loop = asyncio.get_running_loop()
        responses = []
        for call in calls:
            name = getattr(call, "name", "") or ""
            args = dict(getattr(call, "args", None) or {})
            if name == "look_at_screen" and self.vision_tool is not None:
                self.action_performed.emit("looking closely at your screen...", True)
                result = await loop.run_in_executor(None, self.vision_tool, str(args.get("question") or ""))
                responses.append(types.FunctionResponse(id=getattr(call, "id", None), name=name, response=result))
                continue
            handled = None
            for _decls, handler in self.extra_tools:
                handled = await loop.run_in_executor(None, handler, name, args)
                if handled is not None:
                    break
            if handled is not None:
                desc = handled.get("result") or handled.get("status") or handled.get("error") or name
                self.action_performed.emit(f"{name}: {desc}"[:140], bool(handled.get("ok")))
                responses.append(types.FunctionResponse(id=getattr(call, "id", None), name=name, response=handled))
                continue
            if self._controller is None:
                result = {"ok": False, "error": "PC control unavailable"}
            else:
                result = await loop.run_in_executor(None, self._controller.run, name, args)
            desc = result.get("result") or result.get("error") or name
            self.action_performed.emit(f"{name}: {desc}", bool(result.get("ok")))
            responses.append(types.FunctionResponse(id=getattr(call, "id", None), name=name, response=result))
        await asyncio.sleep(0.35)  # let the UI react before showing her the result
        if callable(self.on_action_done):
            try:
                self.on_action_done()
            except Exception:
                pass
        try:
            await session.send_tool_response(function_responses=responses)
        except Exception as exc:
            logger.warning("Tool response failed: %s", exc)

    def _get_outbox(self, timeout: float) -> tuple[str, Any] | None:
        try:
            item = self._outbox.get(timeout=timeout)
        except queue.Empty:
            return None
        return None if item[0] == "wake" else item

    async def _receive(self, session: Any, reconnect: asyncio.Event) -> None:
        try:
            while not reconnect.is_set():
                got_any = False
                async for msg in session.receive():
                    got_any = True
                    if self._stop.is_set():
                        break
                    self._handle_message(msg, reconnect)
                    if reconnect.is_set():
                        break
                if not got_any:
                    await asyncio.sleep(0.1)
        except asyncio.CancelledError:
            raise
        except Exception:
            reconnect.set()
            raise
        reconnect.set()

    def _handle_message(self, msg: Any, reconnect: asyncio.Event) -> None:
        upd = getattr(msg, "session_resumption_update", None)
        if upd is not None and getattr(upd, "resumable", False) and getattr(upd, "new_handle", None):
            self._resume_handle = upd.new_handle

        tc = getattr(msg, "tool_call", None)
        if tc is not None and getattr(tc, "function_calls", None):
            session = getattr(self, "_session", None)
            if session is not None:
                task = asyncio.get_running_loop().create_task(self._run_tools(session, list(tc.function_calls)))
                self._tool_tasks.add(task)
                task.add_done_callback(self._tool_tasks.discard)

        if getattr(msg, "go_away", None) is not None:
            logger.info("Live server asked to reconnect (time left %s)", msg.go_away.time_left)
            reconnect.set()
            return

        sc = getattr(msg, "server_content", None)
        if sc is None:
            return

        if getattr(sc, "interrupted", False):
            self._player.clear()
            self._set_speaking(False)
            if self._reply_text:
                self._reply_text = ""
            self.interrupted.emit()

        it = getattr(sc, "input_transcription", None)
        if it is not None and getattr(it, "text", None):
            self._user_text += it.text
            self._last_user_activity = time.monotonic()
            self._set_listening(True)
            self.user_transcript.emit(self._user_text.strip())

        turn = getattr(sc, "model_turn", None)
        if turn is not None:
            for part in turn.parts or []:
                data = getattr(getattr(part, "inline_data", None), "data", None)
                if data:
                    if self._listening:
                        self._finish_user_turn()
                    self._player.feed(data)
                    self._set_speaking(True)

        ot = getattr(sc, "output_transcription", None)
        if ot is not None and getattr(ot, "text", None):
            if self._listening:
                self._finish_user_turn()
            self._reply_text += ot.text
            self.reply_partial.emit(self._reply_text.strip())

        if getattr(sc, "turn_complete", False) or getattr(sc, "generation_complete", False):
            if self._listening:
                self._finish_user_turn()
            if self._reply_text.strip():
                text = re.sub(r"\s+", " ", self._reply_text).strip()
                self.reply_done.emit(guess_emotion(text), text)
            self._reply_text = ""

    def _finish_user_turn(self) -> None:
        if self._user_text.strip():
            logger.info("User said: %s", self._user_text.strip())
            self.user_turn_done.emit(self._user_text.strip())
        self._user_text = ""
        self._set_listening(False)

    async def _watch_playback(self, reconnect: asyncio.Event) -> None:
        while not reconnect.is_set():
            if self._speaking and not self._player.pending and time.monotonic() - self._player.last_audio_at > 0.35:
                self._set_speaking(False)
            await asyncio.sleep(0.05)

    def _set_connected(self, value: bool) -> None:
        if value != self._connected:
            self._connected = value
            self.connected_changed.emit(value)

    def _set_speaking(self, value: bool) -> None:
        if value != self._speaking:
            self._speaking = value
            self.speaking_state_changed.emit(value)

    def _set_listening(self, value: bool) -> None:
        if value != self._listening:
            self._listening = value
            self.listening_state_changed.emit(value)


BILLING_MESSAGE = (
    "This API key's Google project has billing on with no credits left, so Gemini refuses it. "
    "Create a key in a project without billing (free tier) at aistudio.google.com/apikey."
)


def _is_billing_block(low: str) -> bool:
    return any(k in low for k in ("prepayment credits", "credits are depleted", "402", "billing"))


def _shrink_jpeg(path: str, max_side: int = 1024) -> bytes:
    try:
        from PIL import Image

        with Image.open(path) as im:
            im = im.convert("RGB")
            scale = max_side / float(max(im.size))
            if scale < 1.0:
                im = im.resize((int(im.width * scale), int(im.height * scale)), Image.Resampling.LANCZOS)
            out = io.BytesIO()
            im.save(out, format="JPEG", quality=72)
            return out.getvalue()
    except Exception as exc:
        logger.warning("Could not prepare screenshot %s: %s", path, exc)
        return b""


def _safe_delete(path: str) -> None:
    try:
        p = Path(path)
        if p.is_file():
            p.unlink()
    except OSError:
        pass


__all__ = ["LiveBrain", "guess_emotion", "LIVE_PERSONA"]
