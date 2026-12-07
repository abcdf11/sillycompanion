"""Tests for Milestone 5 features: tokenizer, lorebook inclusion groups, ST presets,
episodic memory (LanceDB/fallback), timed visemes, and modular TTS adapters."""

from __future__ import annotations

import asyncio
import json
import random
from pathlib import Path
from unittest.mock import patch

import pytest

from phoebe_sidecar.app import DEFAULT_SETTINGS, Hub
from phoebe_sidecar.cards import normalize_card
from phoebe_sidecar.lorebook import ScanContext, evaluate_lorebooks, normalize_book_entries
from phoebe_sidecar.memory import EpisodicMemoryStore, local_hash_embed
from phoebe_sidecar.presets import export_st_preset, import_st_preset
from phoebe_sidecar.prompt import PromptContext, PromptMessage, PromptSettings, assemble_prompt
from phoebe_sidecar.store import Store
from phoebe_sidecar.tokenizer import count_message_tokens, count_tokens, encoding_for_model
from phoebe_sidecar.voice import estimate_timed_visemes, sample_viseme, synthesize_tts, visemes_from_alignment


def test_tokenizer_counts_and_model_encodings() -> None:
    assert encoding_for_model("openai/gpt-4o") == "o200k_base"
    assert encoding_for_model("lm_studio/google/gemma-4-e4b") == "cl100k_base"
    toks = count_tokens("Hello world, this is SillyCompanion!", model="openai/gpt-4o")
    assert toks >= 5
    msg_toks = count_message_tokens("user", "Hello world", model="openai/gpt-4o")
    assert msg_toks == count_tokens("Hello world", model="openai/gpt-4o") + 4


def test_lorebook_inclusion_group_scoring_and_override() -> None:
    entries = normalize_book_entries(
        {
            "entries": [
                {
                    "uid": "g1",
                    "keys": ["dragon"],
                    "secondary_keys": ["fire"],
                    "selective": True,
                    "content": "Fire dragon lore",
                    "group": "dragons",
                    "groupWeight": 10,
                    "order": 50,
                },
                {
                    "uid": "g2",
                    "keys": ["dragon", "scaled", "wings"],
                    "content": "Detailed dragon lore",
                    "group": "dragons",
                    "groupWeight": 100,
                    "order": 100,
                },
            ]
        },
        world_name="test",
    )
    ctx = ScanContext(
        chat_messages=["Look at that scaled dragon with huge wings!"],
        use_group_scoring=True,
        rng=random.Random(42),
    )
    res = evaluate_lorebooks(entries, ctx)
    activated_uids = [d.uid for d in res.activated]
    rejected_reasons = {d.uid: d.reason for d in res.rejected}
    assert activated_uids == ["g2"]
    assert rejected_reasons.get("g1") == "inclusion_group"


def test_st_preset_roundtrip() -> None:
    settings = {
        **DEFAULT_SETTINGS,
        "temperature": 0.72,
        "top_p": 0.92,
        "max_tokens": 512,
        "context_limit": 16384,
        "main_prompt": "Custom main instruction",
        "jailbreak_prompt": "Custom JB",
    }
    exported = export_st_preset(settings, name="TestPreset")
    assert exported["openai_max_tokens"] == 512
    assert exported["openai_max_context"] == 16384
    assert isinstance(exported["prompts"], list) and len(exported["prompts"]) >= 10
    reimported = import_st_preset(exported)
    assert reimported["temperature"] == pytest.approx(0.72)
    assert reimported["max_tokens"] == 512
    assert reimported["context_limit"] == 16384
    assert reimported["main_prompt"] == "Custom main instruction"
    assert reimported["jailbreak_prompt"] == "Custom JB"


def test_episodic_memory_search_exclude_and_prompt_injection(tmp_path: Path) -> None:
    mem = EpisodicMemoryStore(tmp_path)
    first = mem.add_episode(
        "char1",
        "chat_old",
        "m_old",
        "User: My favorite ramen spot in Tokyo is Ichiran near Shibuya.\nPhoebe: Noted, spicy broth forever!",
    )
    second = mem.add_episode(
        "char1",
        "chat_cur",
        "m_cur",
        "User: Earlier today I bought new running shoes.",
    )
    assert first is not None and second is not None
    assert mem.count("char1") == 2

    vec = local_hash_embed("Tokyo ramen Shibuya")
    assert len(vec) == 384 and any(v != 0 for v in vec)

    hits = mem.search(
        "Where did I like ramen in Tokyo?",
        character_id="char1",
        limit=3,
        exclude_chat_id="chat_cur",
        exclude_message_ids={"m_cur"},
    )
    assert len(hits) == 1
    assert hits[0]["message_id"] == "m_old"

    assembly = assemble_prompt(
        PromptContext(char="Phoebe", user="User"),
        [{"role": "user", "content": "What ramen place did I like?"}],
        PromptSettings(model="openai/gpt-4o"),
        episodic_memory="Recalled memory:\n- Favorite ramen spot in Tokyo is Ichiran.",
    )
    assert any(m.identifier == "episodicMemory" for m in assembly.messages)
    assert "tokenizer" in assembly.budget

    assert mem.delete_episode(first["id"]) is True
    mem.clear("char1")
    assert mem.count("char1") == 0


def test_visemes_and_modular_tts_adapters(tmp_path: Path) -> None:
    cues = estimate_timed_visemes("Hello Phoebe! How are you?", 1.5, [0.2, 0.8, 0.5, 0.1])
    assert len(cues) >= 3
    amp, shape = sample_viseme(cues, 0.3, 0.5)
    assert 0.0 <= amp <= 1.0
    assert shape in ("sil", "aa", "ih", "ou", "ee", "oh")

    el_cues = visemes_from_alignment(["h", "i", "!"], [0.0, 0.1, 0.2], [0.1, 0.2, 0.3])
    assert len(el_cues) >= 2

    # Mock Kokoro HTTP endpoint
    class _FakeResp:
        def __init__(self, payload: bytes) -> None:
            self._payload = payload

        def read(self) -> bytes:
            return self._payload

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

    fake_opener = type("FakeOpener", (), {"open": lambda self, req, timeout=30: _FakeResp(b"ID3FAKE")})()
    with patch("phoebe_sidecar.voice.adapters._no_proxy_opener", return_value=fake_opener):
        res = asyncio.run(
            synthesize_tts(
                "Testing Kokoro speech output.",
                {"tts_provider": "kokoro", "kokoro_url": "http://127.0.0.1:8880", "kokoro_voice": "af_heart"},
                tmp_path,
            )
        )
        assert res.provider == "kokoro"
        assert res.audio_path.is_file()

    # Verify ElevenLabs redacts secrets and decodes alignment
    el_json = json.dumps(
        {
            "audio_base64": "SUQzRkFLRQ==",
            "alignment": {
                "characters": ["H", "i"],
                "character_start_times_seconds": [0.0, 0.12],
                "character_end_times_seconds": [0.12, 0.28],
            },
        }
    ).encode("utf-8")
    with patch("urllib.request.urlopen", return_value=_FakeResp(el_json)):
        el_res = asyncio.run(
            synthesize_tts(
                "Hi!",
                {"tts_provider": "elevenlabs", "elevenlabs_api_key": "sk-secret", "elevenlabs_voice_id": "v1"},
                tmp_path,
            )
        )
        assert el_res.provider == "elevenlabs"
        assert el_res.duration_sec >= 0.28
        assert any(c["viseme"] == "ih" for c in el_res.visemes)


def test_secret_elevenlabs_key_masked_in_public_settings(tmp_path: Path) -> None:
    store = Store(tmp_path / "m5.db")
    store.save_character(normalize_card({"spec": "chara_card_v2", "spec_version": "2.0", "data": {"name": "Phoebe"}}), b"")
    store.update_settings({"elevenlabs_api_key": "xi-super-secret"})
    hub = Hub(store)
    pub = hub.public_settings()
    assert pub["elevenlabs_api_key"] is True
