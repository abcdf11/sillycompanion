"""Tests for Multi-Preset Library, Non-OpenAI Tokenizers, Vectorized Lorebooks, Rolling Summary, and Avatar Tuning."""

from __future__ import annotations

import asyncio
import base64
import uuid
from pathlib import Path
from typing import Any
from unittest.mock import patch

from fastapi.testclient import TestClient

from phoebe_sidecar.app import Hub, create_app
from phoebe_sidecar.avatars import AvatarPackStore
from phoebe_sidecar.cards import normalize_card
from phoebe_sidecar.lorebook import LoreEntry, Position, ScanContext, evaluate_lorebooks
from phoebe_sidecar.presets import extract_preset_settings
from phoebe_sidecar.prompt import PromptContext, PromptSettings, assemble_prompt
from phoebe_sidecar.store import Store
from phoebe_sidecar.tokenizer import count_tokens, detect_tokenizer_family, tokenizer_name


def _send(ws, type_: str, payload: dict | None = None) -> str:
    frame = {"v": 1, "type": type_, "id": uuid.uuid4().hex, "payload": payload or {}}
    ws.send_json(frame)
    return frame["id"]


def _hello(ws) -> dict:
    _send(ws, "hello", {"client": "studio"})
    assert ws.receive_json()["type"] == "hello.ok"
    snap = ws.receive_json()
    assert snap["type"] == "state.snapshot"
    return snap["payload"]


def _until(ws, type_: str) -> list[dict]:
    frames = []
    for _ in range(30):
        f = ws.receive_json()
        frames.append(f)
        if f["type"] == type_:
            return frames
    raise AssertionError(f"Missing {type_}: {frames}")


def test_multifamily_tokenizers() -> None:
    assert detect_tokenizer_family("openai/gpt-4o") == "openai-o200k"
    assert detect_tokenizer_family("ollama_chat/llama3.1") == "llama3"
    assert detect_tokenizer_family("mistral/mistral-large") == "llama2-sp"
    assert detect_tokenizer_family("ollama_chat/qwen2.5:14b") == "qwen"
    assert detect_tokenizer_family("gemini/gemini-2.5-flash") == "gemma-gemini"
    assert detect_tokenizer_family("deepseek/deepseek-chat") == "deepseek"
    assert detect_tokenizer_family("anthropic/claude-sonnet-4") == "claude"

    assert tokenizer_name("ollama_chat/qwen2.5") == "bpe:qwen-151k"
    assert tokenizer_name("gemini/gemini-2.5-flash") == "sentencepiece:gemini-gemma-256k"
    assert tokenizer_name("mistral/devstral") == "sentencepiece:llama-mistral"
    assert count_tokens("", "gemini/gemini-2.5-flash") == 0
    assert count_tokens("Hello Starlight Cafe! 日本語テスト 1234", "ollama_chat/qwen2.5") > 5


def test_vectorized_lorebook_activation_and_budget() -> None:
    entries = [
        LoreEntry(
            uid="vec1",
            world="Orbital Lore",
            comment="Zero-gravity coffee brewing",
            keys=["unrelated_keyword_xyz"],
            content="Zero-gravity espresso relies on capillary cups aboard the orbital station.",
            position=Position.BEFORE_CHAR,
            order=100,
        ),
        LoreEntry(
            uid="vec2",
            world="Orbital Lore",
            comment="Ancient submarines",
            keys=["submarine_keyword_only"],
            content="Deep ocean diesel submarines dive below the trench.",
            position=Position.BEFORE_CHAR,
            order=90,
        ),
    ]

    # Simple orthogonal semantic vectors: orbital/coffee vs ocean/submarine
    def _mock_embed(txt: str) -> list[float]:
        low = txt.lower()
        if "coffee" in low or "espresso" in low or "orbital" in low:
            return [1.0, 0.0]
        if "submarine" in low or "ocean" in low:
            return [0.0, 1.0]
        return [0.0, 0.0]

    res = evaluate_lorebooks(
        entries,
        ScanContext(
            chat_messages=["I could really go for some espresso right now."],
            vector_enabled=True,
            vector_top_k=2,
            vector_threshold=0.5,
            budget_tokens=500,
            embed_fn=_mock_embed,
        ),
    )
    assert "capillary cups" in res.before_char
    assert "diesel submarines" not in res.before_char
    assert len(res.activated) == 1
    assert res.activated[0].uid == "vec1"
    assert res.activated[0].reason.startswith("vector:")


def test_preset_library_crud_and_secret_exclusion(tmp_path: Path) -> None:
    db = Store(tmp_path / "presets.db")
    try:
        db.update_settings({"api_key": "sk-super-secret", "temperature": 0.42, "max_tokens": 777})
        extracted = extract_preset_settings(db.get_settings({"temperature": 0.9, "api_key": "sk-super-secret", "max_tokens": 777}))
        assert "api_key" not in extracted
        assert extracted["temperature"] == 0.42

        with TestClient(create_app(db, "test-token")) as client:
            with client.websocket_connect("/ws?token=test-token") as ws:
                snap = _hello(ws)
                assert snap["workbench"]["saved_presets"] == []

                _send(ws, "preset.save", {"name": "Precise RP", "kind": "chat_completion"})
                wb_frames = _until(ws, "workbench.state")
                presets = wb_frames[-1]["payload"]["saved_presets"]
                assert len(presets) == 1
                pid = presets[0]["id"]
                assert presets[0]["data"]["temperature"] == 0.42
                assert "api_key" not in presets[0]["data"]
                # saving also marks the preset active and broadcasts the settings
                saved_settings = _until(ws, "settings.changed")[-1]["payload"]["settings"]
                assert saved_settings["active_preset_id"] == pid

                # Change settings, then apply saved preset
                _send(ws, "settings.update", {"patch": {"temperature": 1.3}})
                _until(ws, "settings.changed")
                _send(ws, "preset.apply", {"preset_id": pid})
                applied = _until(ws, "settings.changed")[-1]["payload"]["settings"]
                assert applied["temperature"] == 0.42
                assert applied["active_preset_id"] == pid

                # Importing an ST preset JSON saves it into the library automatically
                _send(
                    ws,
                    "preset.import",
                    {"preset": {"name": "SillyTavern Crisp", "temperature": 0.65, "openai_max_tokens": 512}},
                )
                wb2 = _until(ws, "workbench.state")[-1]["payload"]["saved_presets"]
                assert any(p["name"] == "SillyTavern Crisp" for p in wb2)

                _send(ws, "preset.delete", {"preset_id": pid})
                wb3 = _until(ws, "workbench.state")[-1]["payload"]["saved_presets"]
                assert all(p["id"] != pid for p in wb3)
    finally:
        db.close()


def test_rolling_chat_summary_prompt_and_ws(tmp_path: Path) -> None:
    assembly = assemble_prompt(
        PromptContext(char="Phoebe", user="Alex"),
        [{"role": "user", "content": "Where did we leave the key?"}],
        PromptSettings(),
        chat_summary="They hid the golden key inside the observatory clock.",
    )
    assert any(m.identifier == "chatSummary" and "observatory clock" in m.content for m in assembly.messages)

    db = Store(tmp_path / "summary.db")
    try:
        cid = db.save_character(normalize_card({"name": "Phoebe"}), b"")
        db.update_settings({"active_character_id": cid})
        hub = Hub(db)

        async def _fake_stream(_cfg, _msgs, *_a, **_kw):
            yield "Alex and Phoebe found the ancient map "
            yield "under the cafe floorboards."

        with patch("phoebe_sidecar.app.stream_chat", side_effect=_fake_stream):
            chat_id = hub.ensure_chat(cid)
            db.add_message(chat_id, "user", "Look under the cafe floorboards!")
            db.add_message(chat_id, "assistant", "Whoa, an ancient map!")
            res = asyncio.run(hub.summarize_chat(chat_id, manual=True))
            assert "ancient map" in res["summary"]
            assert res["summary_through_ordinal"] >= 1
            assert "ancient map" in hub.chat_view(chat_id)["summary"]
    finally:
        db.close()


def test_avatar_tuning_preserves_model_url_and_pat_action(tmp_path: Path) -> None:
    vrm_store = AvatarPackStore(tmp_path / "avatars")
    fake_vrm = base64.b64encode(b"glTF" + b"\x00" * 32).decode("ascii")
    created = vrm_store.save_pack(
        {"name": "Neko VRM", "kind": "vrm", "scale": 1.0},
        asset_filename="neko.vrm",
        asset_base64=fake_vrm,
    )
    assert created["model_url"] == "neko.vrm"

    # Saving tuning without re-uploading binary preserves model_url
    tuned = vrm_store.save_pack(
        {
            "name": "Neko VRM",
            "kind": "vrm",
            "scale": 1.35,
            "offset_y": -20,
            "camera_distance": 2.1,
            "expressions": {"HAPPY": "joy", "POKE": "surprised"},
        },
        pack_id=created["id"],
    )
    assert tuned["model_url"] == "neko.vrm"
    assert tuned["scale"] == 1.35
    assert tuned["offset_y"] == -20
    assert tuned["expressions"]["HAPPY"] == "joy"

    db = Store(tmp_path / "pat.db")
    try:
        hub = Hub(db)
        seen: list[tuple[str, dict[str, Any]]] = []

        async def _fake_broadcast(typ: str, payload: dict[str, Any], _re: str | None = None) -> None:
            seen.append((typ, payload))

        hub.broadcast = _fake_broadcast  # type: ignore[method-assign]
        asyncio.run(hub.companion.control("pat"))
        assert ("avatar.emotion", {"emotion": "HAPPY"}) in seen
        assert ("avatar.action", {"action": "PAT"}) in seen
    finally:
        db.close()
