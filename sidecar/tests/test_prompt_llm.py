import asyncio
import sys
from types import SimpleNamespace

from phoebe_sidecar.llm import LlmSettings, request_preview, stream_chat
from phoebe_sidecar.prompt import DEFAULT_ORDER, PromptContext, PromptSettings, build_messages, substitute_macros
from phoebe_sidecar.tags import TagStream


def test_prompt_order_and_card_overrides_match_reference_semantics():
    ctx = PromptContext(char="Phoebe", user="Lin", description="Character definition", persona="User definition", card_system_prompt="{{original}} Extra rule.", card_post_history="Last instruction.", mes_example="<START>\n{{user}}: Hi\n{{char}}: Hello")
    messages = build_messages(ctx, [{"role": "user", "content": "Current turn"}], PromptSettings(main_prompt="Speak as {{char}}.", tag_instructions=False))
    assert messages[0].content == "Speak as Phoebe. Extra rule."
    assert messages[-1].content == "Last instruction."
    assert [m.identifier for m in messages] == sorted([m.identifier for m in messages], key=DEFAULT_ORDER.index)
    assert next(m for m in messages if m.identifier == "dialogueExamples" and m.role == "user").content == "Hi"


def test_tags_can_arrive_split_at_every_character_boundary():
    source = "[EMOTION:HAPPY] Hi [ACTION:WAVE]there!"
    for split in range(len(source) + 1):
        stream = TagStream()
        stream.feed(source[:split])
        stream.feed(source[split:])
        stream.finish()
        assert stream.visible == "Hi there!"
        assert stream.emotion == "HAPPY"
        assert stream.actions == ["WAVE"]


def test_double_colon_dice_macro():
    assert substitute_macros("{{roll::1d1}}", PromptContext(char="Phoebe")) == "1"


def test_provider_specific_samplers_and_no_credentials_in_preview():
    local = request_preview(LlmSettings(model="openai/local", api_key="secret", min_p=0.1, top_k=40), [])
    assert local["extra_body"] == {"min_p": 0.1, "top_k": 40}
    assert "api_key" not in local
    cloud = request_preview(LlmSettings(model="anthropic/test", api_base="", min_p=0.1), [])
    assert "extra_body" not in cloud
    ollama = request_preview(LlmSettings(model="ollama/test", min_p=0.1), [])
    assert ollama["min_p"] == 0.1


def test_stop_cancels_a_provider_that_has_not_returned_headers(monkeypatch):
    async def run():
        started = asyncio.Event()
        cancelled = asyncio.Event()
        async def completion(**kwargs):
            started.set()
            try:
                await asyncio.Event().wait()
            finally:
                cancelled.set()
        monkeypatch.setitem(sys.modules, "litellm", SimpleNamespace(acompletion=completion))
        stop = asyncio.Event()
        async def collect():
            return [delta async for delta in stream_chat(LlmSettings(), [], stop)]
        task = asyncio.create_task(collect())
        await started.wait()
        stop.set()
        assert await asyncio.wait_for(task, 1) == []
        assert cancelled.is_set()
    asyncio.run(run())
