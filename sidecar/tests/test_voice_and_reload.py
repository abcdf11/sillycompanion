import asyncio
import json
import os
import subprocess
import sys
import types
import urllib.request
from types import SimpleNamespace

import numpy as np
import websockets

from phoebe_sidecar.app import Hub, seed_default_character
from phoebe_sidecar.companion import CompanionRuntime
from phoebe_sidecar.legacy.voice_engine import SAMPLE_RATE, VoiceEngine
from phoebe_sidecar.store import Store


def test_clean_for_tts_strips_tags_and_markdown():
    raw = "[EMOTION:SMUG] **Hey** *you*! `code` [ACTION:WAVE]\n# Heading here"
    assert VoiceEngine._clean_for_tts(raw) == "Hey you! code Heading here"


def test_voice_engine_ptt_vad_fallback_and_silence(tmp_path, monkeypatch):
    monkeypatch.setattr(VoiceEngine, "_init_mixer", lambda self: setattr(self, "_mixer_ready", False))
    engine = VoiceEngine(sfx_dir=tmp_path / "sfx", enable_stt=False)
    try:
        notes: list[tuple[bool, str]] = []
        engine.mic_status_changed.connect(lambda ok, msg: notes.append((ok, msg)))

        calls: list[bool] = []

        class FakeWhisper:
            def transcribe(self, audio, language="en", beam_size=1, vad_filter=True):
                calls.append(vad_filter)
                if vad_filter:
                    return [], None
                return [SimpleNamespace(text="hello phoebe")], None

        engine._whisper_model = FakeWhisper()

        engine.start_ptt()
        with engine._ptt_capture_lock:
            # 0.5 seconds of non-silent audio (>= 0.3s triggers vad_filter=False fallback)
            t = np.linspace(0, 0.5, SAMPLE_RATE // 2, dtype=np.float32)
            engine._ptt_chunks.append(0.2 * np.sin(2 * np.pi * 220 * t))
        chunks = engine.take_ptt_audio()
        assert len(chunks) == 1
        assert engine.take_ptt_audio() == []

        text = engine.transcribe_chunks(chunks, emit=False)
        assert text == "hello phoebe"
        assert calls == [True, False]

        # Silence should emit clear status feedback and return empty string
        silent = [np.zeros(SAMPLE_RATE // 2, dtype=np.float32)]
        assert engine.transcribe_chunks(silent, emit=False) == ""
        assert any("silence" in msg.lower() for _, msg in notes)
    finally:
        engine.shutdown()


def test_companion_mic_toggle_and_submit_cancels_active_generation(tmp_path, monkeypatch):
    store = Store(tmp_path / "phoebe.db")
    seed_default_character(store)
    hub = Hub(store)
    companion = hub.companion

    events: list[tuple[str, dict]] = []

    async def fake_broadcast(type_: str, payload: dict, re: str | None = None):
        events.append((type_, payload))

    monkeypatch.setattr(hub, "broadcast", fake_broadcast)

    class FakeStream:
        def __init__(self):
            self.stopped = False
            self.closed = False

        def stop(self):
            self.stopped = True

        def close(self):
            self.closed = True

    fake_sd = types.ModuleType("sounddevice")
    monkeypatch.setitem(sys.modules, "sounddevice", fake_sd)

    monkeypatch.setattr(VoiceEngine, "_init_mixer", lambda self: setattr(self, "_mixer_ready", False))

    async def scenario():
        await companion.start()
        companion.voice = VoiceEngine(sfx_dir=tmp_path / "sfx", enable_stt=False)
        companion.voice.set_muted(True)
        companion.voice.ensure_whisper_loaded = lambda: object()

        fake_stream = FakeStream()

        def fake_open_mic(_sd, _device_spec=None):
            companion.voice._mic_stream = fake_stream
            return ("Fake Headset", 48000)

        companion.voice._open_mic_stream = fake_open_mic
        companion.voice.transcribe_chunks = lambda chunks, emit=False: "hello from mic"

        # Pre-seed an in-flight generation for the active chat to verify it is cancelled
        # and the spoken message is NOT dropped.
        cid = hub.active_character_id()
        assert cid is not None
        chat_id = hub.ensure_chat(cid)
        active_cancel = hub.reserve(chat_id)
        launched: list[str] = []

        def fake_launch(launched_chat_id: str, cancel: asyncio.Event, target=None):
            launched.append(launched_chat_id)
            hub.generations.pop(launched_chat_id, None)

        monkeypatch.setattr(hub, "launch", fake_launch)

        async def finish_old_generation():
            while not active_cancel.is_set():
                await asyncio.sleep(0.01)
            hub.generations.pop(chat_id, None)

        watcher = asyncio.create_task(finish_old_generation())

        await companion.control("mic_start")
        assert companion.listening is True
        assert fake_stream.stopped is False

        with companion.voice._ptt_capture_lock:
            companion.voice._ptt_chunks.append(np.ones(512, dtype=np.float32) * 0.2)

        await companion.control("mic_stop")
        await watcher

        assert companion.listening is False
        assert fake_stream.stopped and fake_stream.closed
        assert active_cancel.is_set()
        assert launched == [chat_id]
        messages = store.messages(chat_id)
        assert any(m.role == "user" and m.text == "hello from mic" for m in messages)

        await companion.close()

    asyncio.run(scenario())


def test_supervised_sidecar_imports_voice_without_deadlock(tmp_path):
    proc = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "phoebe_sidecar",
            "--port",
            "0",
            "--token",
            "testtok",
            "--data-dir",
            str(tmp_path),
        ],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        env={**os.environ, "PHOEBE_SUPERVISED": "1"},
    )
    try:
        assert proc.stdout is not None
        ready_line = proc.stdout.readline()
        assert ready_line.startswith("PHOEBE_SIDECAR_READY "), f"unexpected stdout: {ready_line!r}"
        port = json.loads(ready_line.split(" ", 1)[1])["port"]

        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with opener.open(f"http://127.0.0.1:{port}/health", timeout=3) as resp:
            assert resp.status == 200

        async def exercise():
            async with websockets.connect(f"ws://127.0.0.1:{port}/ws?token=testtok", proxy=None) as ws:
                await ws.send(json.dumps({
                    "v": 1, "type": "hello", "id": "1", "re": None, "ts": 1.0,
                    "payload": {"client": "studio", "version": "0.1.0"},
                }))
                assert json.loads(await asyncio.wait_for(ws.recv(), 3))["type"] == "hello.ok"
                assert json.loads(await asyncio.wait_for(ws.recv(), 3))["type"] == "state.snapshot"

                await ws.send(json.dumps({
                    "v": 1, "type": "settings.update", "id": "2", "re": None, "ts": 1.0,
                    "payload": {"patch": {"voice_enabled": True}},
                }))
                await ws.send(json.dumps({
                    "v": 1, "type": "companion.control", "id": "3", "re": None, "ts": 1.0,
                    "payload": {"action": "poke"},
                }))
                seen_emotion = False
                for _ in range(8):
                    ev = json.loads(await asyncio.wait_for(ws.recv(), 5))
                    if ev["type"] == "avatar.emotion":
                        seen_emotion = True
                        break
                assert seen_emotion

        asyncio.run(exercise())

        # Before the Win32 WaitForSingleObject fix, importing numpy inside voice_engine
        # deadlocked with stdin.read(1) and timed out /health permanently.
        with opener.open(f"http://127.0.0.1:{port}/health", timeout=3) as resp:
            assert resp.status == 200
    finally:
        proc.terminate()
        try:
            proc.communicate(timeout=3)
        except Exception:
            proc.kill()
            proc.communicate()
