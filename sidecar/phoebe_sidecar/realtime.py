"""Native speech-to-speech transport for OpenAI Realtime and Grok Voice."""
from __future__ import annotations

import asyncio
import base64
import json
import queue
import re
import time
from collections.abc import AsyncIterator, Awaitable, Callable
from typing import Any

import numpy as np
from websockets.asyncio.client import ClientConnection, connect
from websockets.exceptions import InvalidStatus
from websockets.protocol import State

from .legacy.live_brain import IN_RATE, OUT_RATE, LiveBrain, guess_emotion
from .live_profiles import realtime_url


class RealtimeConnection(connect):
    def process_redirect(self, exc: Exception) -> Exception:
        # A saved profile authorizes the named endpoint to receive audio and its key.
        return exc


class RealtimeBrain(LiveBrain):
    def __init__(
        self, *, protocol: str, endpoint: str, model: str, voice: str, api_key: str,
        input_device: str, output_device: str, instructions: str,
        initial_lore: str, spoken_context: Callable[[str], Awaitable[str | None]],
        sidecar_loop: asyncio.AbstractEventLoop,
    ) -> None:
        super().__init__(api_key, model, voice, input_device=input_device, output_device=output_device)
        self._protocol = protocol
        self._url = realtime_url(protocol, endpoint, model)
        self._instructions = instructions
        self._initial_lore = initial_lore
        self._session_instructions = ""
        self._spoken_context = spoken_context
        self._sidecar_loop = sidecar_loop
        self._muted = True
        self._turn_pending = False
        self._mic_available = False

    @property
    def is_busy(self) -> bool:
        return self._ptt or self._turn_pending or self.is_speaking

    def require_turn(self) -> None:
        if not self.is_connected:
            raise ValueError("Wait for the Live model to connect.")
        if self._ptt or self._turn_pending:
            raise ValueError("Finish the current Live turn before sending another.")

    def set_muted(self, muted: bool) -> None:
        # Always require an explicit microphone toggle for this transport.
        self._muted = True

    def set_ptt(self, active: bool) -> None:
        if self._ptt == active:
            return
        if active:
            self.require_turn()
            if not self._mic_available:
                raise ValueError("No microphone is available for this call. You can still type.")
            self._player.clear()
            self._set_speaking(False)
        else:
            self._turn_pending = True
        self._ptt = active
        if not active:
            self._outbox.put(("commit", None))
        self._set_listening(active)

    def send_turn(self, text: str, lore: str) -> None:
        self.require_turn()
        self._turn_pending = True
        self._player.clear()
        self._set_speaking(False)
        self._outbox.put(("text", (text, lore)))

    def _thread_main(self) -> None:
        try:
            asyncio.run(self._run_forever())
        except InvalidStatus as exc:
            self.error_occurred.emit(f"Live API connection refused (HTTP {exc.response.status_code}). Check the profile endpoint, model, and API key.")
        except Exception as exc:
            if not self._stop.is_set():
                detail = str(exc) if isinstance(exc, RealtimeError) else type(exc).__name__
                self.error_occurred.emit(f"Live API session ended: {detail}")
        finally:
            self._set_connected(False)
            self._close_mic()
            self._player.stop()
            self.finished.emit()

    def _session_config(self) -> dict[str, Any]:
        audio_format = {"type": "audio/pcm", "rate": OUT_RATE}
        audio_in: dict[str, Any] = {"format": audio_format}
        audio_out: dict[str, Any] = {"format": audio_format}
        config: dict[str, Any] = {"audio": {"input": audio_in, "output": audio_out}}
        if self._protocol == "grok":
            config.update(voice=self._voice, turn_detection=None)
            audio_in["transcription"] = {"model": "grok-transcribe"}
        else:
            config.update(type="realtime", output_modalities=["audio"])
            audio_in.update(transcription={"model": "whisper-1"}, turn_detection=None)
            audio_out["voice"] = self._voice
        return config

    @staticmethod
    async def _send(ws: ClientConnection, event_type: str, **payload: Any) -> None:
        await ws.send(json.dumps({"type": event_type, **payload}))

    async def _events(self, ws: ClientConnection, timeout: float) -> AsyncIterator[dict[str, Any]]:
        deadline = time.monotonic() + timeout
        while not self._stop.is_set():
            if time.monotonic() >= deadline:
                raise TimeoutError
            try:
                event = json.loads(await asyncio.wait_for(ws.recv(), timeout=0.2))
            except TimeoutError:
                continue
            if event.get("type") == "error":
                code = str((event.get("error") or {}).get("code") or "request_rejected")
                if not re.fullmatch(r"[a-z_]{1,80}", code):
                    code = "request_rejected"
                raise RealtimeError(f"provider rejected the request ({code}).")
            yield event

    async def _update_session(self, ws: ClientConnection, lore: str, *, initial: bool = False) -> None:
        instructions = "\n\n".join(filter(None, (self._instructions, lore)))
        if not initial and instructions == self._session_instructions:
            return
        config = self._session_config() if initial else ({"type": "realtime"} if self._protocol == "openai" else {})
        await self._send(ws, "session.update", session={**config, "instructions": instructions})
        async for event in self._events(ws, 12):
            if event["type"] == "session.updated":
                self._session_instructions = instructions
                return

    async def _run_forever(self) -> None:
        self.status_changed.emit(f"Connecting to {self._model}…")
        headers = {"Authorization": f"Bearer {self._api_key}"} if self._api_key else None
        async with RealtimeConnection(self._url, additional_headers=headers, open_timeout=8, close_timeout=1) as ws:
            if self._stop.is_set():
                return
            await self._update_session(ws, self._initial_lore, initial=True)
            if self._stop.is_set():
                return
            try:
                self._player.start()
            except Exception:
                self.error_occurred.emit("Could not open the Live speaker. Check the selected output device.")
            self._mic_available = self._open_mic()
            self._set_connected(True)
            self.status_changed.emit("Live voice connected. Click Mic to talk and again to send.")
            audio_size = 0
            while not self._stop.is_set() and ws.state is State.OPEN:
                if self._ptt or audio_size:
                    audio_size += await self._flush_audio(ws)
                item = self._get_outbox(0)
                if item is None:
                    if self.is_speaking and not self._player.pending:
                        self._set_speaking(False)
                    await asyncio.sleep(0.024)
                    continue
                kind, payload = item
                if kind == "commit":
                    while count := await self._flush_audio(ws):
                        audio_size += count
                    await self._commit_audio(ws, audio_size)
                    audio_size = 0
                elif kind == "text":
                    text, lore = payload
                    await self._send(ws, "conversation.item.create", item={
                        "type": "message", "role": "user", "content": [{"type": "input_text", "text": text}],
                    })
                    await self._respond(ws, lore)
                self._turn_pending = False

    async def _flush_audio(self, ws: ClientConnection) -> int:
        chunks: list[bytes] = []
        for _ in range(8):
            try:
                chunks.append(self._mic_queue.get_nowait())
            except queue.Empty:
                break
        if not chunks:
            return 0
        samples = np.frombuffer(b"".join(chunks), dtype="<i2")
        positions = np.arange(len(samples) * OUT_RATE // IN_RATE) * (IN_RATE / OUT_RATE)
        pcm = np.interp(positions, np.arange(len(samples)), samples).astype("<i2").tobytes()
        await self._send(ws, "input_audio_buffer.append", audio=base64.b64encode(pcm).decode("ascii"))
        return len(samples)

    async def _commit_audio(self, ws: ClientConnection, audio_size: int) -> None:
        if audio_size < IN_RATE // 10:
            await self._send(ws, "input_audio_buffer.clear")
            self.status_changed.emit("No speech captured. Click Mic and try again.")
            return
        await self._send(ws, "input_audio_buffer.commit")
        transcript = ""
        item_id = None
        try:
            async for event in self._events(ws, 12):
                event_type = event["type"]
                if event_type == "input_audio_buffer.committed":
                    item_id = event.get("item_id")
                elif item_id and event.get("item_id") == item_id:
                    if event_type == "conversation.item.input_audio_transcription.completed":
                        transcript = str(event.get("transcript") or "").strip()
                        break
                    if event_type == "conversation.item.input_audio_transcription.failed":
                        break
        except TimeoutError:
            pass
        if not self._stop.is_set():
            if not transcript:
                self.status_changed.emit("The Live API supplied no transcript for lorebook matching.")
            submitted = asyncio.run_coroutine_threadsafe(self._spoken_context(transcript), self._sidecar_loop)
            lore = await asyncio.wait_for(asyncio.wrap_future(submitted), 8)
            if lore is not None:  # The sidecar can handle an explicit request locally.
                await self._respond(ws, lore)

    async def _respond(self, ws: ClientConnection, lore: str) -> None:
        await self._update_session(ws, lore)
        if self._stop.is_set():
            return
        await self._send(ws, "response.create")
        reply = ""
        async for event in self._events(ws, 90):
            event_type = event["type"]
            if event_type in ("response.output_audio.delta", "response.audio.delta"):
                self._player.feed(base64.b64decode(event["delta"]))
                self._set_speaking(True)
            elif event_type in ("response.output_audio_transcript.delta", "response.audio_transcript.delta"):
                reply += event.get("delta", "")
                self.reply_partial.emit(reply.strip())
            elif event_type in ("response.output_audio_transcript.done", "response.audio_transcript.done"):
                reply = event.get("transcript") or reply
            elif event_type == "response.done":
                status = (event.get("response") or {}).get("status")
                if status not in (None, "completed"):
                    self.status_changed.emit("The Live API did not finish its reply.")
                if reply.strip():
                    self.reply_done.emit(guess_emotion(reply), reply.strip())
                return


class RealtimeError(Exception):
    pass
