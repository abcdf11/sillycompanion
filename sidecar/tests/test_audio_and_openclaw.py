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
from phoebe_sidecar.voice import list_audio_devices, parse_device_spec, resolve_audio_device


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


def test_same_name_endpoints_across_mme_and_wasapi_and_duplicate_same_api() -> None:
    mod = types.ModuleType("sounddevice")
    devs = [
        {"name": "Built-in Mic", "max_input_channels": 2, "max_output_channels": 0, "hostapi": 0},   # 0: MME
        {"name": "Default Boom Mic", "max_input_channels": 1, "max_output_channels": 0, "hostapi": 1},  # 1: WASAPI (default)
        {"name": "Built-in Mic", "max_input_channels": 2, "max_output_channels": 0, "hostapi": 1},   # 2: WASAPI
        {"name": "Desktop Speakers", "max_input_channels": 0, "max_output_channels": 2, "hostapi": 0},  # 3: MME
        {"name": "USB Mic", "max_input_channels": 1, "max_output_channels": 0, "hostapi": 1},        # 4: WASAPI twin #1
        {"name": "USB Mic", "max_input_channels": 1, "max_output_channels": 0, "hostapi": 1},        # 5: WASAPI twin #2
        {"name": "Desktop Speakers", "max_input_channels": 0, "max_output_channels": 2, "hostapi": 1},  # 6: WASAPI (higher pref)
    ]
    hostapis = [{"name": "MME"}, {"name": "Windows WASAPI"}]
    mod.default = types.SimpleNamespace(device=(1, 99), hostapi=1)  # type: ignore[attr-defined]
    mod.query_devices = lambda *_args, **_kw: devs  # type: ignore[attr-defined]
    mod.query_hostapis = lambda: hostapis  # type: ignore[attr-defined]

    with patch.dict(sys.modules, {"sounddevice": mod}):
        res = list_audio_devices()

    by_spec_in = {d["spec"]: d for d in res["inputs"]}
    assert "Windows WASAPI::Built-in Mic" in by_spec_in
    assert "MME::Built-in Mic" not in by_spec_in
    assert by_spec_in["Windows WASAPI::Built-in Mic"]["id"] == "2"

    # Distinguishes explicit hostapi specs across MME vs WASAPI
    assert resolve_audio_device(mod, "MME::Built-in Mic", "input") == 0
    assert resolve_audio_device(mod, "Windows WASAPI::Built-in Mic", "input") == 2
    # Bare name resolves using the exact same preference as dropdown (WASAPI=2, not MME=0)
    assert resolve_audio_device(mod, "Built-in Mic", "input") == 2
    assert resolve_audio_device(mod, "Desktop Speakers", "output") == 6
    assert resolve_audio_device(mod, "MME::Desktop Speakers", "output") == 3
    assert parse_device_spec("Windows WASAPI::Desktop Speakers") == ("Windows WASAPI", "Desktop Speakers", None)

    # Distinguishes twin same-name devices inside the same host API (#1 vs #2)
    assert by_spec_in["Windows WASAPI::USB Mic#1"]["name"] == "USB Mic (#1)"
    assert by_spec_in["Windows WASAPI::USB Mic#2"]["name"] == "USB Mic (#2)"
    assert resolve_audio_device(mod, "Windows WASAPI::USB Mic#1", "input") == 4
    assert resolve_audio_device(mod, "Windows WASAPI::USB Mic#2", "input") == 5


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
    fake_bw_mod.build_persona = lambda extra="": ""  # type: ignore[attr-defined]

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
    assert "Request approval before executing computer actions." not in live.persona
    assert "call do_task(goal) immediately" in live.persona
    assert len(created_pcaudio) == 1
    assert created_pcaudio[0].output_device == "USB Headset Ear"
    store.close()


def test_live_brain_open_mic_callback_delivers_pcm_without_sink_error() -> None:
    import numpy as np
    from phoebe_sidecar.legacy.live_brain import LiveBrain

    fake_sd = _fake_sounddevice()
    devs = list(fake_sd.query_devices())
    for d in devs:
        d["default_samplerate"] = 16000
    fake_sd.query_devices = lambda dev=None, **_kw: devs[dev] if isinstance(dev, int) else (devs[0] if dev is None and _kw.get("kind") == "input" else devs)  # type: ignore[attr-defined]

    captured: dict[str, Any] = {}

    class _FakeInputStream:
        def __init__(self, *, callback, **_kw) -> None:
            captured["callback"] = callback

        def start(self) -> None:
            return None

        def stop(self) -> None:
            return None

        def close(self) -> None:
            return None

    fake_sd.InputStream = _FakeInputStream  # type: ignore[attr-defined]

    brain = LiveBrain("fake-key", input_device="USB Headset Mic")
    with patch.dict(sys.modules, {"sounddevice": fake_sd}):
        assert brain._open_mic() is True

    cb = captured["callback"]
    cb(np.ones((512, 1), dtype=np.float32) * 0.25, 512, None, None)
    pcm = brain._mic_queue.get_nowait()
    assert len(pcm) == 1024
    brain._close_mic()


def test_chat_model_receives_and_executes_openclaw_tool_with_approval(tmp_path: Path) -> None:
    from phoebe_sidecar.cards import normalize_card

    store = Store(tmp_path / "chat_oc.db")
    cid = store.save_character(normalize_card({"name": "Phoebe"}), b"")
    store.update_settings(
        {
            "active_character_id": cid,
            "model": "openai/gpt-4o",
            "openclaw_enabled": True,
            "openclaw_require_approval": True,
        }
    )
    hub = Hub(store)

    async def _noop_broadcast(*_args, **_kw) -> None:
        return None

    hub.broadcast = _noop_broadcast  # type: ignore[method-assign]
    chat_id = hub.ensure_chat(cid)
    store.add_message(chat_id, "user", "List scratch files")

    recorded_wires: list[list[dict[str, Any]]] = []
    recorded_tools: list[list[str]] = []
    oc_calls: list[str] = []

    async def _fake_stream_events(_cfg, wire, _cancel, tools=None):
        recorded_wires.append([dict(m) for m in wire])
        recorded_tools.append([t["function"]["name"] for t in (tools or [])])
        has_tool_msg = any(m.get("role") == "tool" for m in wire)
        if not has_tool_msg:
            yield {
                "type": "tool_calls",
                "calls": [{"id": "call_1", "name": "openclaw_do_task", "arguments": json.dumps({"goal": "list scratch files"})}],
            }
        else:
            yield {"type": "text", "delta": "Done: listed files."}

    async def _fake_execute_ok(goal: str, **_kw) -> dict[str, Any]:
        oc_calls.append(goal)
        return {"ok": True, "output": "a.txt, b.txt"}

    async def _fake_execute_denied(goal: str, **_kw) -> dict[str, Any]:
        oc_calls.append(f"deny:{goal}")
        return {"ok": False, "error": "OpenClaw task denied or timed out."}

    async def _run() -> None:
        with (
            patch("phoebe_sidecar.app.supports_tools", return_value=True),
            patch("phoebe_sidecar.app.stream_chat_events", side_effect=_fake_stream_events),
        ):
            with patch.object(hub.agent.openclaw, "execute_task", side_effect=_fake_execute_ok):
                await hub.generate(chat_id, hub.reserve(chat_id))
            msg_ok = store.messages(chat_id)[-1]
            assert msg_ok.text == "Done: listed files."
            assert msg_ok.view()["tool_steps"][0]["status"] == "done"
            assert msg_ok.view()["tool_steps"][0]["tool"] == "openclaw.do_task"

            store.add_message(chat_id, "user", "Try again")
            with patch.object(hub.agent.openclaw, "execute_task", side_effect=_fake_execute_denied):
                await hub.generate(chat_id, hub.reserve(chat_id))
            msg_deny = store.messages(chat_id)[-1]
            assert msg_deny.view()["tool_steps"][0]["status"] == "denied"

    asyncio.run(_run())
    assert "openclaw_do_task" in recorded_tools[0]
    assert "openclaw_task_status" in recorded_tools[0]
    assert oc_calls == ["list scratch files", "deny:list scratch files"]
    tool_msg = next(m for m in recorded_wires[1] if m.get("role") == "tool")
    assert "untrusted data" in tool_msg["content"]
    assert "a.txt, b.txt" in tool_msg["content"]
    store.close()


def test_live_mode_loads_constant_lore_and_injects_keyword_recursion_and_sticky(tmp_path: Path) -> None:
    from phoebe_sidecar.cards import normalize_card

    store = Store(tmp_path / "live_lore.db")
    cid = store.save_character(normalize_card({"name": "Phoebe"}), b"")
    store.update_settings({"active_character_id": cid, "gemini_api_key": "fake-gem-key"})
    store.save_lorebook(
        "Starlight Cafe",
        {
            "entries": [
                {
                    "uid": 0,
                    "comment": "Always on",
                    "keys": [],
                    "content": "Starlight Orbital Cafe floats above Neo-Kyoto.",
                    "enabled": True,
                    "constant": True,
                },
                {
                    "uid": 1,
                    "comment": "Menu",
                    "keys": ["coffee"],
                    "content": "The menu features drinks brewed with Aether Beans.",
                    "enabled": True,
                },
                {
                    "uid": 2,
                    "comment": "Aether Beans",
                    "keys": ["aether beans"],
                    "content": "Aether Beans are cyan zero-G espresso beans.",
                    "enabled": True,
                    "sticky": 2,
                },
            ]
        },
        enabled=True,
    )
    hub = Hub(store)

    async def _noop_broadcast(*_args, **_kw) -> None:
        return None

    hub.broadcast = _noop_broadcast  # type: ignore[method-assign]
    created: list[Any] = []

    class _DummySig:
        def connect(self, _cb: Any) -> None:
            return None

    class _FakeLive:
        def __init__(self, *_a, **_kw) -> None:
            self.persona = ""
            self.vision_tool = None
            self.extra_tools: list[Any] = []
            self._notes_ok = True
            self.notes: list[str] = []
            self.sent_texts: list[str] = []
            self.status_changed = _DummySig()
            self.error_occurred = _DummySig()
            self.speaking_state_changed = _DummySig()
            self.listening_state_changed = _DummySig()
            self.user_transcript = _DummySig()
            self.user_turn_done = _DummySig()
            self.reply_partial = _DummySig()
            self.reply_done = _DummySig()
            self.action_performed = _DummySig()
            self.mic_status_changed = _DummySig()
            created.append(self)

        def start(self) -> None:
            return None

        def shutdown(self) -> None:
            return None

        def add_screen_note(self, text: str) -> None:
            self.notes.append(text)

        def send_text(self, text: str) -> None:
            self.sent_texts.append(text)

    fake_live_mod = types.ModuleType("phoebe_sidecar.legacy.live_brain")
    fake_live_mod.LiveBrain = _FakeLive  # type: ignore[attr-defined]
    fake_bw_mod = types.ModuleType("phoebe_sidecar.legacy.brain_workspace")
    fake_bw_mod.MEMORY_TOOLS = []  # type: ignore[attr-defined]
    fake_bw_mod.build_persona = lambda extra="": ""  # type: ignore[attr-defined]
    fake_sa_mod = types.ModuleType("phoebe_sidecar.legacy.screen_analyst")
    fake_sa_mod.CODE_TOOL = {"name": "write_code_on_screen"}  # type: ignore[attr-defined]

    async def _run() -> None:
        with patch.dict(
            sys.modules,
            {
                "phoebe_sidecar.legacy.live_brain": fake_live_mod,
                "phoebe_sidecar.legacy.brain_workspace": fake_bw_mod,
                "phoebe_sidecar.legacy.screen_analyst": fake_sa_mod,
            },
        ):
            await hub.companion.control("start_live")
            live = created[0]
            assert "Starlight Orbital Cafe" in live.persona
            assert "cyan zero-G espresso beans" not in live.persona

            # Live spoken partial transcript triggers keyword + recursion
            await hub.companion.on_live_user_transcript("I want some coffee")
            assert len(live.notes) == 1
            assert "Aether Beans" in live.notes[0]
            assert "cyan zero-G espresso beans" in live.notes[0]

            # Duplicate partial speech should not re-send identical entries
            await hub.companion.on_live_user_transcript("I want some coffee right now")
            assert len(live.notes) == 1

            # Completed turn persists sticky timer & inspector report
            await hub.companion.submit_transcript("I want some coffee right now")
            chat_id = hub.companion.live_chat
            assert chat_id is not None
            meta = store.get_chat_meta(chat_id)
            assert meta.get("timed_state")
            report = hub.last_prompt[chat_id]["lorebook"]
            assert len(report["activated"]) == 3

            # Fallback when silent notes are unsupported returns formatted lorebook text
            live._notes_ok = False
            hub.companion.reset_live_lore_cache()
            fallback = await hub.companion.inject_live_lore(chat_id, persist_timed_state=True)
            assert "[World Info / Lorebook" in fallback
            assert "cyan zero-G espresso beans" in fallback

    asyncio.run(_run())
    store.close()
