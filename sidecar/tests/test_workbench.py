"""Tests for the SillyTavern-style Workbench & Direct Backend subsystems."""

from __future__ import annotations

import asyncio
import json
import random
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from phoebe_sidecar.app import DEFAULT_SETTINGS, Hub, create_app
from phoebe_sidecar.backends import (
    INSTRUCT_TEMPLATES,
    MODEL_PRESETS,
    PROVIDER_CATALOG,
    format_instruct_prompt,
    list_backend_models,
    list_instruct_templates,
    stream_text_completion,
)
from phoebe_sidecar.cards import normalize_card
from phoebe_sidecar.llm import LlmSettings
from phoebe_sidecar.macro_vars import MacroVariables
from phoebe_sidecar.store import Store
from phoebe_sidecar.workbench import (
    apply_regex_scripts,
    build_chunk_records,
    chunk_text,
    generate_image,
    normalize_regex_script,
    pick_group_speaker,
    run_stscript,
    search_databank,
    translate_text,
)


class _FakeHeaders(dict):
    def get(self, key: str, default: Any = None) -> Any:
        for k, v in self.items():
            if k.lower() == key.lower():
                return v
        return default


class _FakeHttpResponse:
    def __init__(self, body: bytes, content_type: str = "application/json") -> None:
        self._lines = body.splitlines(keepends=True)
        self._raw = body
        self._pos = 0
        self.headers = _FakeHeaders({"Content-Type": content_type})

    def read(self) -> bytes:
        return self._raw

    def __iter__(self):
        return iter(self._lines)

    def __enter__(self):
        return self

    def __exit__(self, *args) -> None:
        return None


def test_catalog_presets_and_instruct_templates() -> None:
    assert len(PROVIDER_CATALOG) == 19
    backends = {p["backend"] for p in PROVIDER_CATALOG}
    assert {"litellm", "koboldcpp", "llamacpp", "ooba_text", "novelai", "horde"}.issubset(backends)
    assert len(MODEL_PRESETS) == 8
    assert {m["id"] for m in MODEL_PRESETS} >= {
        "gemma",
        "llama3",
        "qwen_chatml",
        "mistral",
        "deepseek",
        "claude",
        "gpt4o",
        "gemini",
    }

    msgs = [
        {"role": "system", "content": "Be kind."},
        {"role": "user", "content": "Hello"},
        {"role": "assistant", "content": "Hi there!"},
        {"role": "user", "content": "How are you?"},
    ]
    for tpl_id in INSTRUCT_TEMPLATES:
        prompt, stops = format_instruct_prompt(msgs, tpl_id, char_name="Phoebe", user_name="Alex")
        assert "Hello" in prompt and "How are you?" in prompt
        assert isinstance(stops, list)
    assert "<|im_start|>assistant" in format_instruct_prompt(msgs, "chatml")[0]
    assert "<|start_header_id|>assistant<|end_header_id|>" in format_instruct_prompt(msgs, "llama3")[0]
    assert "<start_of_turn>model" in format_instruct_prompt(msgs, "gemma")[0]
    assert any(item["id"] == "deepseek" for item in list_instruct_templates())


def test_direct_text_completion_kobold_and_llamacpp_and_model_list() -> None:
    captured_requests: list[tuple[str, dict[str, Any]]] = []

    class _MockOpener:
        def open(self, req, timeout: int = 30):
            url = req.full_url if hasattr(req, "full_url") else str(req)
            if url.endswith("/api/v1/model"):
                return _FakeHttpResponse(json.dumps({"result": "koboldcpp/gemma-2-9b"}).encode("utf-8"))
            if url.endswith("/v1/models"):
                return _FakeHttpResponse(json.dumps({"data": [{"id": "qwen2.5-7b-instruct"}]}).encode("utf-8"))
            body = json.loads(req.data.decode("utf-8"))
            captured_requests.append((url, body))
            if "/api/extra/generate/stream" in url:
                sse = b'data: {"token": "Hello"}\n\ndata: {"token": " world"}\n\n'
                return _FakeHttpResponse(sse, content_type="text/event-stream")
            if "/completion" in url:
                sse = b'data: {"content": "Llama"}\n\ndata: {"content": " reply", "stop": true}\n\n'
                return _FakeHttpResponse(sse, content_type="text/event-stream")
            raise AssertionError(f"Unexpected URL: {url}")

    async def _run() -> None:
        with patch("phoebe_sidecar.backends.text_completion._opener", return_value=_MockOpener()):
            kobold_models = await list_backend_models("koboldcpp", "http://127.0.0.1:5001")
            assert kobold_models == ["koboldcpp/gemma-2-9b"]
            ooba_models = await list_backend_models("ooba_text", "http://127.0.0.1:5000")
            assert ooba_models == ["qwen2.5-7b-instruct"]

            cfg_kobold = LlmSettings(
                backend="koboldcpp",
                api_mode="text",
                api_base="http://127.0.0.1:5001",
                instruct_template="chatml",
                dry_multiplier=0.8,
                xtc_threshold=0.15,
                mirostat_mode=2,
                stop_strings="STOP_HERE",
            )
            chunks = [c async for c in stream_text_completion(cfg_kobold, [{"role": "user", "content": "Hi"}])]
            assert "".join(chunks) == "Hello world"

            cfg_llama = LlmSettings(
                backend="llamacpp",
                api_mode="text",
                api_base="http://127.0.0.1:8080",
                instruct_template="llama3",
                dry_multiplier=0.5,
                xtc_probability=0.4,
                mirostat_mode=1,
                stop_strings="END_TURN",
            )
            chunks2 = [c async for c in stream_text_completion(cfg_llama, [{"role": "user", "content": "Hi"}])]
            assert "".join(chunks2) == "Llama reply"

    asyncio.run(_run())
    k_url, k_body = captured_requests[0]
    assert k_url == "http://127.0.0.1:5001/api/extra/generate/stream"
    assert k_body["dry_multiplier"] == 0.8
    assert k_body["xtc_threshold"] == 0.15
    assert k_body["mirostat"] == 2
    assert "STOP_HERE" in k_body["stop_sequence"]

    l_url, l_body = captured_requests[1]
    assert l_url == "http://127.0.0.1:8080/completion"
    assert l_body["dry_multiplier"] == 0.5
    assert l_body["xtc_probability"] == 0.4
    assert l_body["mirostat"] == 1
    assert "END_TURN" in l_body["stop"]


def test_regex_scripts_placements_depth_trim_and_resilience() -> None:
    st_raw = normalize_regex_script(
        {
            "scriptName": "Strip asterisks",
            "findRegex": r"/\*([^*]+)\*/g",
            "replaceString": "[{{match}}]",
            "placement": [2],
            "minDepth": 0,
            "maxDepth": 2,
            "trimStrings": ["*"],
        }
    )
    bad = {"name": "Broken", "enabled": True, "find_regex": "[unclosed(", "replace_string": "x", "placement": ["ai_output"]}
    scripts = [st_raw, bad]

    out = apply_regex_scripts("She *waves* warmly.", scripts, "ai_output", depth=1)
    assert out == "She [waves] warmly."
    # Outside maxDepth
    assert apply_regex_scripts("She *waves*.", scripts, "ai_output", depth=4) == "She *waves*."
    # Wrong placement
    assert apply_regex_scripts("She *waves*.", scripts, "user_input", depth=1) == "She *waves*."


def test_stscript_pipeline_variables_roll_if_and_hooks() -> None:
    sent: list[str] = []
    v = MacroVariables()

    async def _run() -> dict[str, Any]:
        return await run_stscript(
            "/roll 1d1+4 | /setvar key=score {{pipe}} | /addvar key=score 2 | /if {{getvar::score}} == 7 /send Lucky {{getvar::score}} | /echo {{pipe}}",
            variables=v,
            actions={"send": lambda txt: sent.append(txt) or txt},
        )

    res = asyncio.run(_run())
    assert sent == ["Lucky 7"]
    assert res["output"] == "Lucky 7"
    assert str(v.local["score"]) == "7"
    res2 = asyncio.run(run_stscript("/flushvar key=score | /getvar key=score", variables=v))
    assert res2["output"] == ""


def test_group_chat_speaker_selection() -> None:
    chars = {
        "a": normalize_card({"name": "Alice", "extensions": {"talkativeness": 0.9}}),
        "b": normalize_card({"name": "Bob", "extensions": {"talkativeness": 0.2}}),
        "c": normalize_card({"name": "Cara", "extensions": {"talkativeness": 0.5}}),
    }
    group = {
        "member_ids": ["a", "b", "c"],
        "muted_ids": ["c"],
        "activation_strategy": "natural",
        "allow_self_responses": False,
    }
    # Mentions win in natural mode
    assert pick_group_speaker(group, chars, last_text="Hey @Bob what do you think?", last_speaker_id="a") == "b"
    # List round-robin rotates eligible unmuted members
    list_group = {**group, "activation_strategy": "list"}
    assert pick_group_speaker(list_group, chars, last_speaker_id="a") == "b"
    assert pick_group_speaker(list_group, chars, last_speaker_id="b") == "a"
    # Pooled respects allow_self_responses=False
    pooled_group = {**group, "activation_strategy": "pooled"}
    assert pick_group_speaker(pooled_group, chars, last_speaker_id="a", rng=random.Random(1)) == "b"
    # Manual picks nobody automatically
    assert pick_group_speaker({**group, "activation_strategy": "manual"}, chars) is None


def test_databank_chunking_and_scoped_search() -> None:
    text = "SillyCompanion runs a local SQLite WAL store. " * 25 + "\n\nPhoebe loves green tea and rainy afternoons."
    chunks = chunk_text(text, chunk_chars=240, overlap=40)
    assert len(chunks) >= 2
    records_global = build_chunk_records(text)
    records_char_b = build_chunk_records("Secret spaceship blueprint codes for Mars mission.")
    docs = [
        {"id": "d1", "name": "notes.md", "scope": "global", "scope_id": "", "enabled": True, "chunks": records_global},
        {"id": "d2", "name": "mars.md", "scope": "character", "scope_id": "char-b", "enabled": True, "chunks": records_char_b},
        {"id": "d3", "name": "chatonly.md", "scope": "chat", "scope_id": "chat-1", "enabled": True, "chunks": records_char_b},
    ]
    hits_a = search_databank("green tea rainy", docs, character_id="char-a", chat_id="chat-other")
    assert hits_a and hits_a[0]["doc_id"] == "d1"
    assert all(h["doc_id"] == "d1" for h in hits_a)
    hits_b = search_databank("spaceship blueprint Mars", docs, character_id="char-b", chat_id="chat-1")
    assert {h["doc_id"] for h in hits_b} >= {"d2", "d3"}


def test_extensions_image_gen_and_translate_redaction(tmp_path: Path) -> None:
    fake_png = b"\x89PNG\r\n\x1a\nfakeimage"

    class _ExtOpener:
        def open(self, req, timeout: int = 30):
            url = req.full_url if hasattr(req, "full_url") else str(req)
            if "/sdapi/v1/txt2img" in url:
                import base64

                return _FakeHttpResponse(json.dumps({"images": [base64.b64encode(fake_png).decode("ascii")]}).encode("utf-8"))
            if "libretranslate" in url or "/translate" in url:
                return _FakeHttpResponse(json.dumps({"translatedText": "Xin chao"}).encode("utf-8"))
            raise AssertionError(url)

    async def _run() -> None:
        with patch("phoebe_sidecar.workbench.extensions._opener", return_value=_ExtOpener()):
            img = await generate_image(
                "tea cup",
                {"image_provider": "a1111", "image_url": "http://127.0.0.1:7860"},
                tmp_path,
            )
            assert (tmp_path / img["filename"]).read_bytes() == fake_png
            tr = await translate_text(
                "Hello",
                "vi",
                {"translate_provider": "libretranslate", "translate_url": "http://127.0.0.1:5000"},
            )
            assert tr == {"text": "Xin chao", "target_lang": "vi", "provider": "libretranslate"}

        class _ErrOpener:
            def open(self, req, timeout: int = 30):
                raise RuntimeError("boom with sk-secret-key-999")

        with patch("phoebe_sidecar.workbench.extensions._opener", return_value=_ErrOpener()):
            # Without the free fallback the provider error surfaces, redacted.
            with pytest.raises(RuntimeError) as exc_info:
                await generate_image(
                    "sunset",
                    {"image_provider": "openai", "image_api_key": "sk-secret-key-999", "image_fallback_free": False},
                    tmp_path,
                )
            assert "sk-secret-key-999" not in str(exc_info.value)

            # With the fallback (default) the reason is redacted too; never call the real service.
            with patch("phoebe_sidecar.workbench.extensions._call_pollinations", return_value=fake_png):
                img = await generate_image(
                    "sunset",
                    {"image_provider": "openai", "image_api_key": "sk-secret-key-999"},
                    tmp_path,
                )
            assert img["fallback_used"] is True and img["provider"] == "pollinations"
            assert "sk-secret-key-999" not in img["fallback_reason"]

    asyncio.run(_run())


def test_store_workbench_crud_and_app_secrets_and_generated_route(tmp_path: Path) -> None:
    store = Store(tmp_path / "studio.db")
    cid = store.save_character(normalize_card({"name": "Phoebe"}), b"")
    chat_id = store.create_chat(cid, title="Group")

    sid = store.save_regex_script(name="Rule", find_regex="foo", replace_string="bar", placement=["ai_output"])
    assert len(store.list_regex_scripts()) == 1
    store.delete_regex_script(sid)
    assert store.list_regex_scripts() == []

    qrid = store.save_quick_reply(label="Wave", command="/emote happy", icon="👋")
    assert len(store.list_quick_replies()) == 1
    store.delete_quick_reply(qrid)
    assert store.list_quick_replies() == []

    gid = store.save_group(name="Crew", member_ids=[cid], chat_id=chat_id)
    assert store.get_group_for_chat(chat_id)["id"] == gid
    store.delete_group(gid)

    did = store.save_databank_doc(name="lore.txt", content="hello", chunks=[{"text": "hello", "vector": [1.0]}])
    store.toggle_databank_doc(did, False)
    assert store.list_databank_docs()[0]["enabled"] is False
    store.delete_databank_doc(did)

    msg = store.add_message(chat_id, "assistant", "Hi!", {"speaker_id": cid, "speaker_name": "Phoebe"})
    assert msg.view()["speaker_name"] == "Phoebe"

    store.update_settings(
        {
            "novelai_api_key": "nai-secret",
            "horde_api_key": "horde-secret",
            "image_api_key": "img-secret",
            "translate_api_key": "deepl-secret",
        }
    )
    app = create_app(store, token="test-tok")
    hub: Hub = app.state.hub
    pub = hub.public_settings()
    for secret_k in ("novelai_api_key", "horde_api_key", "image_api_key", "translate_api_key"):
        assert pub[secret_k] is True

    gen_dir = tmp_path / "generated"
    gen_dir.mkdir(parents=True, exist_ok=True)
    (gen_dir / "img_abc123.png").write_bytes(b"\x89PNG\r\n\x1a\n")

    client = TestClient(app)
    assert client.get("/generated/img_abc123.png?token=wrong").status_code in (401, 403)
    assert client.get("/generated/..%2Fstudio.db?token=test-tok").status_code in (400, 404)
    assert client.get("/generated/bad_file.txt?token=test-tok").status_code == 400
    ok = client.get("/generated/img_abc123.png?token=test-tok")
    assert ok.status_code == 200
    assert ok.content == b"\x89PNG\r\n\x1a\n"
    store.close()
