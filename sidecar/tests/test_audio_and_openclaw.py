"""Tests for audio input/output device selection and OpenClaw Live permission fixes."""

from __future__ import annotations

import asyncio
import io
import json
import sys
import types
import urllib.error
from pathlib import Path
from typing import Any
from unittest.mock import patch

from phoebe_sidecar.agent.openclaw import OPENCLAW_LIVE_TOOLS
from phoebe_sidecar.app import Hub
from phoebe_sidecar.protocol import SettingsPatch
from phoebe_sidecar.store import Store
from phoebe_sidecar.voice import list_audio_devices, resolve_audio_device


def _fake_sounddevice() -> types.ModuleType:
    mod = types.ModuleType("sounddevice")
    devs = [
        {"name": "Built-in Mic", "max_input_channels": 2, "max_output_channels": 0, "hostapi": 0},
        {"name": "USB Headset Mic", "max_input_channels": 1, "max_output_channels": 0, "hostapi": 1},
        {"name": "Built-in Mic", "max_input_channels": 2, "max_output_channels": 0, "hostapi": 1},
        {"name": "Desktop Speakers", "max_input_channels": 0, "max_output_channels": 2, "hostapi": 0},
        {"name": "USB Headset Ear", "max_input_channels": 0, "max_output_channels": 2, "hostapi": 1},
    ]
    hostapis = [{"name": "MME"}, {"name": "Windows WASAPI"}]
    mod.default = types.SimpleNamespace(device=(0, 3), hostapi=1)  # type: ignore[attr-defined]
    mod.query_devices = lambda *_args, **_kw: devs  # type: ignore[attr-defined]
    mod.query_hostapis = lambda: hostapis  # type: ignore[attr-defined]
    return mod


def test_audio_device_resolution_and_enumeration() -> None:
    fake_sd = _fake_sounddevice()
    assert resolve_audio_device(fake_sd, "", "input") is None
    assert resolve_audio_device(fake_sd, "1", "input") == 1
    assert resolve_audio_device(fake_sd, "1", "output") is None  # index 1 has 0 output channels
    assert resolve_audio_device(fake_sd, "USB Headset Ear", "output") == 4
    assert resolve_audio_device(fake_sd, "headset mic", "input") == 1

    with patch.dict(sys.modules, {"sounddevice": fake_sd}):
        res = list_audio_devices()
    assert res["error"] is None
    in_names = [d["name"] for d in res["inputs"]]
    out_names = [d["name"] for d in res["outputs"]]
    assert in_names == ["Built-in Mic", "USB Headset Mic"]  # deduplicated
    assert out_names == ["Desktop Speakers", "USB Headset Ear"]

    patch_model = SettingsPatch(audio_input_device="USB Headset Mic", audio_output_device="USB Headset Ear")
    assert patch_model.audio_input_device == "USB Headset Mic"
    assert patch_model.audio_output_device == "USB Headset Ear"


def test_openclaw_http_error_diagnostics(tmp_path: Path) -> None:
    store = Store(tmp_path / "oc.db")
    hub = Hub(store)
    oc = hub.agent.openclaw

    err_401 = urllib.error.HTTPError("http://127.0.0.1:18800/v1/chat/completions", 401, "Unauthorized", {}, io.BytesIO(b""))
    msg_401 = oc._http_error_message(err_401, "tok-abc")
    assert "401" in msg_401 and "Gateway token" in msg_401

    err_403 = urllib.error.HTTPError(
        "http://127.0.0.1:18800/v1/chat/completions",
        403,
        "Forbidden",
        {},
        io.BytesIO(json.dumps({"error": {"message": "missing scope"}}).encode("utf-8")),
    )
    msg_403 = oc._http_error_message(err_403, "tok-abc")
    assert "403" in msg_403 and "chatCompletions" in msg_403
    store.close()


def test_start_live_full_enables_openclaw_passes_audio_devices_and_guards_pc_controller(tmp_path: Path) -> None:
    store = Store(tmp_path / "live_full.db")
    store.update_settings(
        {
            "gemini_api_key": "fake-gem-key",
            "pc_control_enabled": False,
            "openclaw_enabled": False,
            "pet_blindfold": False,
            "audio_input_device": "USB Headset Mic",
            "audio_output_device": "USB Headset Ear",
        }
    )
    hub = Hub(store)
    broadcasted: list[tuple[str, dict[str, Any]]] = []

    async def _fake_broadcast(typ: str, payload: dict[str, Any], _re: str | None = None) -> None:
        broadcasted.append((typ, payload))

    hub.broadcast = _fake_broadcast  # type: ignore[method-assign]

    created_live: list[Any] = []
    created_pcaudio: list[Any] = []

    class _DummySignal:
        def connect(self, _cb: Any) -> None:
            return None

    class _DummyLiveBrain:
        def __init__(
            self,
            api_key: str,
            model: str,
            voice: str,
            *,
            controller: Any = None,
            input_device: str = "",
            output_device: str = "",
        ) -> None:
            self.api_key = api_key
            self.model = model
            self.voice = voice
            self.controller = controller
            self.input_device = input_device
            self.output_device = output_device
            self.persona = ""
            self.vision_tool = None
            self.extra_tools: list[Any] = []
            self.status_changed = _DummySignal()
            self.error_occurred = _DummySignal()
            self.speaking_state_changed = _DummySignal()
            self.listening_state_changed = _DummySignal()
            self.user_turn_done = _DummySignal()
            self.reply_partial = _DummySignal()
            self.reply_done = _DummySignal()
            self.action_performed = _DummySignal()
            self.mic_status_changed = _DummySignal()
            created_live.append(self)

        def start(self) -> None:
            return None

        def shutdown(self) -> None:
            return None

    class _DummyStreamer:
        def __init__(self, _cb: Any) -> None:
            return None

        def start(self) -> None:
            return None

        def set_paused(self, _p: bool) -> None:
            return None

        def stop(self) -> None:
            return None

    class _DummyPcAudio:
        def __init__(self, api_key: str, _cb: Any, *, is_suppressed: Any = None, output_device: str = "") -> None:
            self.output_device = output_device
            created_pcaudio.append(self)

        def start(self) -> None:
            return None

        def set_paused(self, _p: bool) -> None:
            return None

        def stop(self) -> None:
            return None

    fake_live_mod = types.ModuleType("phoebe_sidecar.legacy.live_brain")
    fake_live_mod.LiveBrain = _DummyLiveBrain  # type: ignore[attr-defined]
    fake_analyst_mod = types.ModuleType("phoebe_sidecar.legacy.screen_analyst")
    fake_analyst_mod.CODE_TOOL = {"name": "write_code_on_screen"}  # type: ignore[attr-defined]
    fake_analyst_mod.ScreenAnalyst = lambda *_a, **_kw: object()  # type: ignore[attr-defined]
    fake_stream_mod = types.ModuleType("phoebe_sidecar.legacy.screen_stream")
    fake_stream_mod.ScreenStreamer = _DummyStreamer  # type: ignore[attr-defined]
    fake_pcaudio_mod = types.ModuleType("phoebe_sidecar.legacy.pc_audio")
    fake_pcaudio_mod.PcAudioListener = _DummyPcAudio  # type: ignore[attr-defined]
    fake_bw_mod = types.ModuleType("phoebe_sidecar.legacy.brain_workspace")
    fake_bw_mod.MEMORY_TOOLS = []  # type: ignore[attr-defined]

    async def _run() -> None:
        with patch.dict(
            sys.modules,
            {
                "phoebe_sidecar.legacy.live_brain": fake_live_mod,
                "phoebe_sidecar.legacy.screen_analyst": fake_analyst_mod,
                "phoebe_sidecar.legacy.screen_stream": fake_stream_mod,
                "phoebe_sidecar.legacy.pc_audio": fake_pcaudio_mod,
                "phoebe_sidecar.legacy.brain_workspace": fake_bw_mod,
            },
        ):
            await hub.companion.control("start_live_full")

    asyncio.run(_run())
    assert hub.settings()["openclaw_enabled"] is True
    assert len(created_live) == 1
    live = created_live[0]
    assert live.controller is None
    assert live.input_device == "USB Headset Mic"
    assert live.output_device == "USB Headset Ear"
    assert any(decls is OPENCLAW_LIVE_TOOLS for decls, _handler in live.extra_tools)
    assert len(created_pcaudio) == 1
    assert created_pcaudio[0].output_device == "USB Headset Ear"
    store.close()
