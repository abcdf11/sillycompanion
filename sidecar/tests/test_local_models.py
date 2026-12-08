"""Local-model regressions: thinking-model headroom and mixed embedding spaces in memory."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from phoebe_sidecar import llm
from phoebe_sidecar.llm import REASONING_HEADROOM, LlmSettings, effective_max_tokens, request_preview
from phoebe_sidecar.memory import episodic
from phoebe_sidecar.memory.embeddings import EMBEDDING_DIM, local_hash_embed


@pytest.fixture(autouse=True)
def _reset_learned_reasoners():
    llm._learned_reasoners.clear()
    yield
    llm._learned_reasoners.clear()


@pytest.mark.parametrize(
    "model",
    [
        "lm_studio/google/gemma-4-e4b",
        "ollama_chat/qwen3:8b",
        "ollama_chat/hf.co/ccore/Qwen3.5-4B-3D-Coder:Q4_K_M",
        "openai/deepseek-r1-distill-qwen-7b",
        "lm_studio/openai/gpt-oss-20b",
    ],
)
def test_thinking_models_get_reasoning_headroom(model: str) -> None:
    cfg = LlmSettings(model=model, max_tokens=400)
    assert effective_max_tokens(cfg) == 400 + REASONING_HEADROOM
    assert request_preview(cfg, [{"role": "user", "content": "hi"}])["max_tokens"] == 400 + REASONING_HEADROOM


def test_plain_models_keep_the_reply_budget() -> None:
    cfg = LlmSettings(model="lm_studio/meta-llama-3.1-8b-instruct", max_tokens=400)
    assert effective_max_tokens(cfg) == 400


def test_route_that_streams_reasoning_is_learned() -> None:
    cfg = LlmSettings(model="lm_studio/some-new-model", api_base="http://127.0.0.1:1234/v1", max_tokens=300)
    chunk = SimpleNamespace(choices=[SimpleNamespace(delta=SimpleNamespace(reasoning_content="thinking...", content=None))])
    plain = SimpleNamespace(choices=[SimpleNamespace(delta=SimpleNamespace(content="hi"))])
    assert llm._chunk_has_reasoning(chunk)
    assert not llm._chunk_has_reasoning(plain)
    assert effective_max_tokens(cfg) == 300
    llm._note_reasoning(cfg)
    assert effective_max_tokens(cfg) == 300 + REASONING_HEADROOM
    # another server running a same-named model is tracked separately
    other = LlmSettings(model="lm_studio/some-new-model", api_base="http://127.0.0.1:9999/v1", max_tokens=300)
    assert effective_max_tokens(other) == 300


def test_direct_text_preview_reports_the_real_budget() -> None:
    cfg = LlmSettings(model="google/gemma-4-e2b", backend="ooba_text", api_mode="text", max_tokens=250)
    assert request_preview(cfg, [{"role": "user", "content": "hi"}])["max_tokens"] == 250


def _fake_model_embed(text: str, model: str = "", api_base: str = "", api_key: str = "") -> list[float]:
    """768-dim 'model' vectors that are deliberately unlike the 384-dim hash space."""
    if not model:
        return local_hash_embed(text)
    base = local_hash_embed(text)
    return base + base  # 768 dims, same direction structure, different space size


def test_memory_recall_spans_model_and_fallback_vectors(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(episodic, "embed_text", _fake_model_embed)
    store = episodic.EpisodicMemoryStore(tmp_path)
    store._lance_checked = True  # exercise the local index deterministically
    store._table = None
    # saved before an embedding model was configured (or while its server was down)
    store.add_episode("c1", "chat", "m1", "The user's cat is named Mochi and sleeps on the keyboard.")
    # saved with the local embedding model
    store.add_episode("c1", "chat", "m2", "The user loves strawberry cake and bakes on weekends.", embedding_model="lm_studio/nomic")

    vecs = {r["message_id"]: len(r["vector"]) for r in store._load_json()}
    assert vecs == {"m1": EMBEDDING_DIM, "m2": EMBEDDING_DIM * 2}

    cat = store.search("what is my cat named Mochi doing", character_id="c1", embedding_model="lm_studio/nomic")
    cake = store.search("strawberry cake baking", character_id="c1", embedding_model="lm_studio/nomic")
    assert cat and cat[0]["message_id"] == "m1"
    assert cake and cake[0]["message_id"] == "m2"


def test_fallback_memories_upgrade_without_duplicates_in_lancedb(tmp_path, monkeypatch) -> None:
    pytest.importorskip("lancedb")
    monkeypatch.setattr(episodic, "embed_text", _fake_model_embed)
    store = episodic.EpisodicMemoryStore(tmp_path)
    model = "lm_studio/nomic"
    store.add_episode("c1", "chat", "m1", "The user's cat is named Mochi and sleeps on the keyboard.")
    store.add_episode("c1", "chat", "m2", "The user loves strawberry cake and bakes on weekends.", embedding_model=model)
    store.add_episode("c2", "chat", "m3", "The user is learning Rust for a desktop app project.", embedding_model=model)
    assert store.backend_name == "lancedb"
    assert store._table.count_rows() == 1  # fallback-size vector went to LanceDB

    # list/count/delete must see memories in both stores
    assert store.count("c1") == 2 and store.count() == 3
    assert sorted(e["message_id"] for e in store.list_episodes("c1")) == ["m1", "m2"]

    # a search with the model reachable re-embeds the fallback memory once
    hits = store.search("cat named Mochi", character_id="c1", embedding_model=model)
    assert hits and hits[0]["message_id"] == "m1"
    assert store._table.count_rows() == 0
    assert store.count("c1") == 2

    # re-indexing a message replaces its old copy instead of duplicating it
    store.add_episode("c1", "chat", "m2", "The user loves strawberry cake and bakes on weekends.", embedding_model=model)
    episodes = store.list_episodes("c1")
    assert sorted(e["message_id"] for e in episodes) == ["m1", "m2"]

    target = next(e["id"] for e in episodes if e["message_id"] == "m1")
    assert store.delete_episode(target) is True
    assert store.delete_episode(target) is False
    assert [e["message_id"] for e in store.list_episodes("c1")] == ["m2"]

    store.clear("c1")
    assert store.count("c1") == 0 and store.count("c2") == 1
