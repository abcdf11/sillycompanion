"""Native full-duplex speech-to-speech transport (Haru-4B, speech.cpp, Moshi / PersonaPlex)."""

from __future__ import annotations

import asyncio
import base64
import json
import logging
import queue
import re
import shlex
import socket
import subprocess
import sys
import threading
import time
from ipaddress import ip_address
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import numpy as np
from websockets.asyncio.client import ClientConnection, connect
from websockets.exceptions import InvalidStatus
from websockets.protocol import State

from .legacy.live_brain import IN_RATE, OUT_RATE, LiveBrain, guess_emotion
from .live_profiles import realtime_url

logger = logging.getLogger("phoebe.sidecar.full_duplex")

_UNSAFE_CMD_RE = re.compile(r"[&|;><`$\r\n\x00]")
MAX_REF_AUDIO_BYTES = 8 * 1024 * 1024  # 8 MiB cap for inline reference voice cloning clip


def resample_pcm16(pcm: bytes, src_rate: int, dst_rate: int) -> bytes:
    """Linearly resample mono signed 16-bit little-endian PCM between sample rates."""
    if not pcm or src_rate <= 0 or dst_rate <= 0 or src_rate == dst_rate:
        return pcm
    samples = np.frombuffer(pcm, dtype="<i2")
    if len(samples) == 0:
        return b""
    out_len = max(1, int(round(len(samples) * dst_rate / float(src_rate))))
    positions = np.linspace(0.0, max(0, len(samples) - 1), num=out_len, endpoint=False)
    return np.interp(positions, np.arange(len(samples)), samples).astype("<i2").tobytes()


def encode_client_audio_frame(protocol: str, pcm: bytes) -> bytes:
    """Wrap raw PCM16 frame bytes according to the target full-duplex wire protocol."""
    if protocol == "moshi":
        return b"\x01" + pcm
    return pcm


def decode_server_frame(
    protocol: str,
    frame: bytes | str,
    *,
    audio_format: str = "pcm16",
) -> tuple[str, Any]:
    """Decode one server frame into (kind, payload).

    Returns one of:
      - ``("audio", pcm16_bytes)``
      - ``("text", text_delta)``
      - ``("turn_done", dict)``
      - ``("interrupted", dict)``
      - ``("config", dict)``
      - ``("error", error_str)``
      - ``("noop", None)``
    """
    if isinstance(frame, (bytes, bytearray)):
        raw = bytes(frame)
        if not raw:
            return "noop", None
        if protocol == "moshi":
            tag = raw[0]
            body = raw[1:]
            if tag == 0x01:
                if audio_format == "float32" and len(body) >= 4 and len(body) % 4 == 0:
                    f32 = np.frombuffer(body, dtype="<f4")
                    return "audio", (np.clip(f32, -1.0, 1.0) * 32767.0).astype("<i2").tobytes()
                return "audio", body
            if tag == 0x02:
                return "text", body.decode("utf-8", errors="replace")
            return "noop", None
        if audio_format == "float32" and len(raw) >= 4 and len(raw) % 4 == 0:
            f32 = np.frombuffer(raw, dtype="<f4")
            return "audio", (np.clip(f32, -1.0, 1.0) * 32767.0).astype("<i2").tobytes()
        return "audio", raw

    try:
        msg = json.loads(frame)
    except (ValueError, TypeError):
        clean = str(frame or "")
        return ("text", clean) if clean else ("noop", None)

    if not isinstance(msg, dict):
        return "noop", None

    ev_type = str(msg.get("type") or msg.get("event") or "").strip().lower()
    if ev_type == "error":
        err = msg.get("error")
        if isinstance(err, dict):
            err = err.get("message") or err.get("code") or json.dumps(err)
        return "error", str(err or msg.get("message") or "Full-duplex server error")
    if ev_type in ("config", "ready", "session.updated", "session.created"):
        return "config", msg
    if ev_type in ("interrupted", "barge_in", "input_audio_buffer.speech_started"):
        return "interrupted", msg
    if ev_type in ("turn_done", "done", "response.done", "eos"):
        return "turn_done", msg

    b64_audio = msg.get("audio") or msg.get("pcm") or msg.get("data") or (
        msg.get("delta") if "audio" in ev_type else ""
    )
    if isinstance(b64_audio, str) and b64_audio:
        try:
            pcm = base64.b64decode(b64_audio)
            return "audio", pcm
        except Exception:
            pass

    txt = msg.get("text") or msg.get("transcript") or msg.get("token") or (
        msg.get("delta") if "audio" not in ev_type else ""
    )
    if isinstance(txt, str) and txt:
        return "text", txt

    return "noop", None


def parse_server_command(command: str, *, model_path: str = "", model: str = "", ref_audio_path: str = "") -> list[str]:
    """Tokenize a local server launch command safely without shell evaluation."""
    raw = (command or "").strip()
    if not raw:
        return []
    if _UNSAFE_CMD_RE.search(raw):
        raise ValueError("Server launch command contains disallowed shell characters.")
    tokens = shlex.split(raw, posix=(sys.platform != "win32"))
    resolved: list[str] = []
    for tok in tokens:
        if len(tok) >= 2 and tok[0] == tok[-1] and tok[0] in ('"', "'"):
            tok = tok[1:-1]
        tok = (
            tok.replace("{model_path}", model_path or "")
            .replace("{model}", model or "")
            .replace("{ref_audio}", ref_audio_path or "")
        )
        if tok:
            resolved.append(tok)
    return resolved


class FullDuplexBrain(LiveBrain):
    """Continuous bidirectional PCM WebSocket transport for local speech-to-speech models."""

    def __init__(
        self,
        *,
        protocol: str,
        endpoint: str,
        model: str,
        voice: str,
        api_key: str,
        input_device: str,
        output_device: str,
        instructions: str,
        model_path: str = "",
        server_command: str = "",
        ref_audio_path: str = "",
        sample_rate: int = 24000,
        frame_ms: int = 133,
        full_duplex: bool = True,
    ) -> None:
        super().__init__(api_key, model, voice, input_device=input_device, output_device=output_device)
        self._protocol = protocol
        self._url = realtime_url(protocol, endpoint, model)
        self._instructions = instructions
        self._model_path = (model_path or "").strip()
        self._server_command = (server_command or "").strip()
        self._ref_audio_path = (ref_audio_path or "").strip()
        self._sample_rate = max(8000, min(48000, int(sample_rate or 24000)))
        self._frame_ms = max(20, min(500, int(frame_ms or 133)))
        self._full_duplex = bool(full_duplex)
        self._muted = not self._full_duplex
        self._ptt = self._full_duplex
        self._mic_available = False
        self._proc: subprocess.Popen[bytes] | None = None
        self._server_audio_format = "pcm16"
        self._server_rate = self._sample_rate

    def set_muted(self, muted: bool) -> None:
        self._muted = bool(muted)
        if not self._full_duplex:
            self._ptt = not self._muted
        self._set_listening(not self._muted and self._mic_available)

    def set_ptt(self, active: bool) -> None:
        self._ptt = bool(active)
        self._muted = not self._ptt
        if self._ptt and not self._full_duplex:
            self._player.clear()
            self._set_speaking(False)
        elif not self._ptt and not self._full_duplex:
            self._outbox.put(("audio_end", None))
        self._set_listening(self._ptt and self._mic_available)

    def send_text(self, text: str) -> None:
        clean = (text or "").strip()
        if clean:
            self._outbox.put(("text", clean))

    def shutdown(self) -> None:
        super().shutdown()
        self._stop_server()

    def _port_open(self, host: str, port: int) -> bool:
        try:
            with socket.create_connection((host, port), timeout=0.4):
                return True
        except OSError:
            return False

    def _maybe_spawn_server(self) -> None:
        if not self._server_command:
            return
        parsed = urlsplit(self._url)
        host = parsed.hostname or "127.0.0.1"
        port = parsed.port or (443 if parsed.scheme == "wss" else 80)
        try:
            is_local = host == "localhost" or ip_address(host).is_loopback
        except ValueError:
            is_local = False
        if not is_local:
            return
        if self._port_open(host, port):
            return
        argv = parse_server_command(
            self._server_command,
            model_path=self._model_path,
            model=self._model,
            ref_audio_path=self._ref_audio_path,
        )
        if not argv:
            return
        self.status_changed.emit(f"Starting local speech server ({Path(argv[0]).name})…")
        self._proc = subprocess.Popen(
            argv,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        deadline = time.monotonic() + 45.0
        while not self._stop.is_set() and time.monotonic() < deadline:
            if self._proc.poll() is not None:
                raise RuntimeError(f"Local speech server exited early (code {self._proc.returncode}).")
            if self._port_open(host, port):
                return
            time.sleep(0.25)
        if not self._stop.is_set() and not self._port_open(host, port):
            raise TimeoutError(f"Local speech server did not bind {host}:{port} within 45s.")

    def _stop_server(self) -> None:
        proc, self._proc = self._proc, None
        if proc is None:
            return
        try:
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=3.0)
                except subprocess.TimeoutExpired:
                    proc.kill()
        except Exception:
            pass

    def _build_session_hello(self) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "type": "config",
            "protocol": self._protocol,
            "model": self._model,
            "voice": self._voice,
            "instructions": self._instructions,
            "sample_rate": self._sample_rate,
            "frame_ms": self._frame_ms,
            "full_duplex": self._full_duplex,
        }
        if self._model_path:
            payload["model_path"] = self._model_path
        if self._ref_audio_path:
            rp = Path(self._ref_audio_path)
            if rp.is_file() and rp.stat().st_size <= MAX_REF_AUDIO_BYTES:
                payload["ref_audio_path"] = str(rp)
                payload["voice_prompt_b64"] = base64.b64encode(rp.read_bytes()).decode("ascii")
                payload["voice_prompt_ext"] = rp.suffix.lower().lstrip(".")
        return payload

    def _thread_main(self) -> None:
        try:
            self._maybe_spawn_server()
            if not self._stop.is_set():
                asyncio.run(self._run_forever())
        except InvalidStatus as exc:
            self.error_occurred.emit(
                f"Full-duplex server refused connection (HTTP {exc.response.status_code}). Check endpoint {self._url}."
            )
        except Exception as exc:
            if not self._stop.is_set():
                self.error_occurred.emit(f"Full-duplex call ended: {exc}")
        finally:
            self._set_connected(False)
            self._set_listening(False)
            self._close_mic()
            self._player.stop()
            self._stop_server()
            self.finished.emit()

    async def _send_loop(self, ws: ClientConnection) -> None:
        frame_samples = max(160, int(round(self._sample_rate * self._frame_ms / 1000.0)))
        frame_bytes = frame_samples * 2
        pending_pcm = bytearray()

        while not self._stop.is_set() and ws.state is State.OPEN:
            drained: list[bytes] = []
            for _ in range(12):
                try:
                    drained.append(self._mic_queue.get_nowait())
                except queue.Empty:
                    break
            if drained and not (self._muted and not self._ptt):
                resampled = resample_pcm16(b"".join(drained), IN_RATE, self._sample_rate)
                pending_pcm.extend(resampled)
                while len(pending_pcm) >= frame_bytes:
                    chunk = bytes(pending_pcm[:frame_bytes])
                    del pending_pcm[:frame_bytes]
                    await ws.send(encode_client_audio_frame(self._protocol, chunk))

            item = self._get_outbox(0)
            while item is not None:
                kind, payload = item
                if kind == "text" and isinstance(payload, str):
                    await ws.send(json.dumps({"type": "text", "text": payload}))
                elif kind == "audio_end":
                    if pending_pcm:
                        chunk = bytes(pending_pcm)
                        pending_pcm.clear()
                        await ws.send(encode_client_audio_frame(self._protocol, chunk))
                    await ws.send(json.dumps({"type": "audio_end"}))
                item = self._get_outbox(0)

            if self.is_speaking and not self._player.pending:
                self._set_speaking(False)
            await asyncio.sleep(0.02)

    async def _recv_loop(self, ws: ClientConnection) -> None:
        reply_buf = ""
        while not self._stop.is_set() and ws.state is State.OPEN:
            try:
                raw = await asyncio.wait_for(ws.recv(), timeout=0.2)
            except TimeoutError:
                continue
            kind, payload = decode_server_frame(
                self._protocol,
                raw,
                audio_format=self._server_audio_format,
            )
            if kind == "config" and isinstance(payload, dict):
                fmt = str(payload.get("audio_format") or "").lower()
                if fmt in ("pcm16", "float32"):
                    self._server_audio_format = fmt
                rate = payload.get("sample_rate")
                if isinstance(rate, int) and 8000 <= rate <= 48000:
                    self._server_rate = rate
            elif kind == "audio" and isinstance(payload, (bytes, bytearray)):
                pcm_out = resample_pcm16(bytes(payload), self._server_rate, OUT_RATE)
                if pcm_out:
                    self._player.feed(pcm_out)
                    self._set_speaking(True)
            elif kind == "text" and isinstance(payload, str):
                reply_buf += payload
                clean = reply_buf.strip()
                if clean:
                    self.reply_partial.emit(clean)
            elif kind == "interrupted":
                self._player.clear()
                self._set_speaking(False)
            elif kind == "turn_done":
                clean = reply_buf.strip()
                if clean:
                    self.reply_done.emit(guess_emotion(clean), clean)
                reply_buf = ""
            elif kind == "error":
                raise RuntimeError(str(payload))

        if reply_buf.strip():
            clean = reply_buf.strip()
            self.reply_done.emit(guess_emotion(clean), clean)

    async def _run_forever(self) -> None:
        self.status_changed.emit(f"Connecting full-duplex stream to {self._url}…")
        headers = {"Authorization": f"Bearer {self._api_key}"} if self._api_key else None
        async with connect(self._url, additional_headers=headers, open_timeout=10, close_timeout=1) as ws:
            if self._stop.is_set():
                return
            try:
                await ws.send(json.dumps(self._build_session_hello()))
            except Exception:
                pass
            try:
                self._player.start()
            except Exception:
                self.error_occurred.emit("Could not open the Live speaker. Check your output device.")
            self._mic_available = self._open_mic()
            self._set_connected(True)
            self._set_listening(not self._muted and self._mic_available)
            mode_label = "Full-duplex call live (speak anytime)" if self._full_duplex else "Voice call ready (click Mic to talk)"
            self.status_changed.emit(mode_label)
            await asyncio.gather(self._send_loop(ws), self._recv_loop(ws))


__all__ = [
    "FullDuplexBrain",
    "decode_server_frame",
    "encode_client_audio_frame",
    "parse_server_command",
    "resample_pcm16",
]
