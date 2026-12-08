"""Tests for local/custom image generation, Pollinations free API fallback, and Vision chat attachments."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from phoebe_sidecar.app import DEFAULT_SETTINGS, Hub, create_app
from phoebe_sidecar.llm import LlmSettings
from phoebe_sidecar.prompt import PromptMessage
from phoebe_sidecar.store import Store
from phoebe_sidecar.workbench.extensions import generate_image, render_comfy_workflow
from phoebe_sidecar.workbench.vision import (
    caption_image,
    is_vision_unsupported_error,
    resolve_media_path,
    sanitize_wire_for_preview,
    save_attachment,
)

# Valid minimal 1x1 PNG bytes
_TINY_PNG = (
    b"\x89PNG\r\n\x1a\n"
    b"\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x06\x00\x00\x00\x1f\x15c4"
    b"\x00\x00\x00\nIDATx\x9cc`\x00\x00\x00\x02\x00\x01H\xaf\xa4q"
    b"\x00\x00\x00\x00IEND\xaeB`\x82"
)


def test_comfy_workflow_placeholder_substitution() -> None:
    raw = json.dumps(
        {
            "3": {
                "class_type": "KSampler",
                "inputs": {
                    "seed": "%seed%",
                    "steps": "%steps%",
                    "cfg": "%cfg%",
                },
            },
            "4": {"class_type": "CheckpointLoaderSimple", "inputs": {"ckpt_name": "%model%"}},
            "5": {"class_type": "EmptyLatentImage", "inputs": {"width": "%width%", "height": "%height%"}},
            "6": {"class_type": "CLIPTextEncode", "inputs": {"text": "masterpiece, %prompt%"}},
            "7": {"class_type": "CLIPTextEncode", "inputs": {"text": "%negative_prompt%"}},
        }
    )
    rendered = render_comfy_workflow(
        raw,
        prompt='girl with "quotes"\nand neon lights',
        negative_prompt="blurry",
        seed=12345,
        steps=28,
        cfg=6.5,
        width=1024,
        height=768,
        model="flux1-dev.safetensors",
    )
    assert "prompt" in rendered
    wf = rendered["prompt"]
    assert wf["3"]["inputs"]["seed"] == 12345
    assert wf["3"]["inputs"]["steps"] == 28
    assert wf["3"]["inputs"]["cfg"] == 6.5
    assert wf["4"]["inputs"]["ckpt_name"] == "flux1-dev.safetensors"
    assert wf["5"]["inputs"]["width"] == 1024
    assert wf["5"]["inputs"]["height"] == 768
    assert 'girl with "quotes"\nand neon lights' in wf["6"]["inputs"]["text"]
    assert wf["7"]["inputs"]["text"] == "blurry"


def test_generate_image_a1111_and_free_pollinations_fallback(tmp_path: Path) -> None:
    captured: dict[str, Any] = {}

    def _fake_a1111(prompt: str, **kwargs: Any) -> bytes:
        captured["prompt"] = prompt
        captured.update(kwargs)
        return _TINY_PNG

    settings = {
        "image_provider": "a1111",
        "image_url": "http://127.0.0.1:7860",
        "image_model": "animagine-xl.safetensors",
        "image_negative_prompt": "bad hands",
        "image_prompt_prefix": "best quality",
        "image_prompt_suffix": "cinematic light",
        "image_width": 832,
        "image_height": 1216,
        "image_steps": 30,
        "image_cfg": 5.5,
        "image_sampler": "Euler a",
        "image_seed": 777,
        "image_fallback_free": True,
    }
    with patch("phoebe_sidecar.workbench.extensions._call_a1111", side_effect=_fake_a1111):
        res = asyncio.run(generate_image("phoebe smiling", settings, tmp_path / "gen"))

    assert res["provider"] == "a111"[:-1] + "11"  # "a1111"
    assert res["fallback_used"] is False
    assert captured["prompt"] == "best quality, phoebe smiling, cinematic light"
    assert captured["negative_prompt"] == "bad hands"
    assert captured["model"] == "animagine-xl.safetensors"
    assert captured["steps"] == 30
    assert (tmp_path / "gen" / res["filename"]).is_file()

    # Now verify automatic revert to free Pollinations when local provider fails
    with (
        patch("phoebe_sidecar.workbench.extensions._call_a1111", side_effect=ConnectionRefusedError("offline")),
        patch("phoebe_sidecar.workbench.extensions._call_pollinations", return_value=_TINY_PNG) as mock_poly,
    ):
        fb = asyncio.run(generate_image("fallback test", settings, tmp_path / "gen"))

    mock_poly.assert_called_once()
    assert fb["provider"] == "pollinations"
    assert fb["requested_provider"] == "a1111"
    assert fb["fallback_used"] is True
    assert "offline" in fb["fallback_reason"]

    # When fallback is disabled, local error propagates
    no_fb = {**settings, "image_fallback_free": False}
    with patch("phoebe_sidecar.workbench.extensions._call_a1111", side_effect=ConnectionRefusedError("offline")):
        with pytest.raises(ConnectionRefusedError):
            asyncio.run(generate_image("no fallback", no_fb, tmp_path / "gen"))


def test_attachment_upload_and_path_traversal(tmp_path: Path) -> None:
    with pytest.raises(ValueError):
        save_attachment(b"not an image", "bad.txt", tmp_path / "att")
    with pytest.raises(ValueError):
        resolve_media_path("../escape.png", tmp_path / "att")

    store = Store(tmp_path / "phoebe.db")
    try:
        client = TestClient(create_app(store, "test-token"))
        resp = client.post(
            "/attachments/upload?token=test-token&filename=sample.png",
            content=_TINY_PNG,
            headers={"Content-Type": "application/octet-stream"},
        )
        assert resp.status_code == 200
        att = resp.json()["attachment"]
        assert att["filename"].startswith("att_")
        assert att["mime"] == "image/png"

        asset = client.get(f"/attachments/{att['filename']}?token=test-token")
        assert asset.status_code == 200
        assert asset.content == _TINY_PNG
    finally:
        store.close()


def test_vision_wire_encoding_caption_fallback_and_preview_redaction(tmp_path: Path) -> None:
    store = Store(tmp_path / "phoebe.db")
    try:
        hub = Hub(store)
        att_info = save_attachment(_TINY_PNG, "shot.png", tmp_path / "attachments")
        char_id = store.save_character({"spec": "chara_card_v2", "spec_version": "2.0", "data": {"name": "Phoebe"}}, None)
        chat_id = hub.ensure_chat(char_id)
        msg = store.add_message(chat_id, "user", "What is in this photo?", {"attachments": [att_info]})

        prompt = [
            PromptMessage("system", "You are Phoebe.", "main"),
            PromptMessage("system", "[Start a new Chat]", "chatHistory"),
            PromptMessage("user", "What is in this photo?", "chatHistory"),
        ]
        cfg = LlmSettings(model="lm_studio/google/gemma-4-e4b", backend="litellm", api_mode="chat")
        s_native = {**DEFAULT_SETTINGS, "vision_mode": "native", "vision_max_images": 4}
        wire, has_native = asyncio.run(hub._prepare_vision_wire(prompt, [msg], cfg, s_native))
        assert has_native is True
        user_content = wire[-1]["content"]
        assert isinstance(user_content, list)
        assert user_content[0] == {"type": "text", "text": "What is in this photo?"}
        assert user_content[1]["type"] == "image_url"
        assert str(user_content[1]["image_url"]["url"]).startswith("data:image/png;base64,")

        preview = sanitize_wire_for_preview(wire)
        assert "[image data omitted" in preview[-1]["content"][1]["image_url"]["url"]
        # Original wire stays intact for model inference
        assert str(wire[-1]["content"][1]["image_url"]["url"]).startswith("data:image/png;base64,")

        # Caption mode with Pollinations free fallback
        with patch("phoebe_sidecar.workbench.vision._call_pollinations_vision", return_value="A tiny 1x1 test PNG") as mock_vis:
            cap_wire, cap_native = asyncio.run(hub._prepare_vision_wire(prompt, [msg], cfg, s_native, force_caption=True))
        mock_vis.assert_called_once()
        assert cap_native is False
        assert "[Attached image: A tiny 1x1 test PNG]" in cap_wire[-1]["content"]
        assert is_vision_unsupported_error(RuntimeError("This model does not support image_url inputs (no mmproj)"))
    finally:
        store.close()


def test_caption_image_falls_back_to_free_pollinations_when_local_fails(tmp_path: Path) -> None:
    att = save_attachment(_TINY_PNG, "clip.png", tmp_path / "attachments")
    path = tmp_path / "attachments" / att["filename"]
    settings = {
        "vision_model": "lm_studio/local-broken-vlm",
        "vision_api_base": "http://127.0.0.1:1234/v1",
        "vision_fallback_free": True,
    }
    with (
        patch("litellm.completion", side_effect=ConnectionRefusedError("LM Studio down")),
        patch("phoebe_sidecar.workbench.vision._call_pollinations_vision", return_value="Sunset skyline"),
    ):
        res = asyncio.run(caption_image(path, settings))
    assert res["provider"] == "pollinations-free"
    assert res["fallback_used"] is True
    assert res["caption"] == "Sunset skyline"
