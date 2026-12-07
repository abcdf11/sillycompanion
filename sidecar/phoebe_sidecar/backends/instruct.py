"""Instruct & Context prompt templates for Text Completion backends."""

from __future__ import annotations

from typing import Any

INSTRUCT_TEMPLATES: dict[str, dict[str, Any]] = {
    "chatml": {
        "name": "ChatML (Qwen / Hermes / Yi)",
        "system_prefix": "<|im_start|>system\n",
        "system_suffix": "<|im_end|>\n",
        "user_prefix": "<|im_start|>user\n",
        "user_suffix": "<|im_end|>\n",
        "assistant_prefix": "<|im_start|>assistant\n",
        "assistant_suffix": "<|im_end|>\n",
        "stop": ["<|im_end|>", "<|im_start|>"],
    },
    "llama3": {
        "name": "Llama 3 Instruct",
        "bos": "<|begin_of_text|>",
        "system_prefix": "<|start_header_id|>system<|end_header_id|>\n\n",
        "system_suffix": "<|eot_id|>",
        "user_prefix": "<|start_header_id|>user<|end_header_id|>\n\n",
        "user_suffix": "<|eot_id|>",
        "assistant_prefix": "<|start_header_id|>assistant<|end_header_id|>\n\n",
        "assistant_suffix": "<|eot_id|>",
        "stop": ["<|eot_id|>", "<|end_of_text|>"],
    },
    "gemma": {
        "name": "Gemma 2 / 3 / 4",
        "bos": "<bos>",
        "system_prefix": "<start_of_turn>user\n[System Note]\n",
        "system_suffix": "<end_of_turn>\n",
        "user_prefix": "<start_of_turn>user\n",
        "user_suffix": "<end_of_turn>\n",
        "assistant_prefix": "<start_of_turn>model\n",
        "assistant_suffix": "<end_of_turn>\n",
        "stop": ["<end_of_turn>", "<eos>"],
    },
    "mistral": {
        "name": "Mistral / Mixtral [INST]",
        "bos": "<s>",
        "system_prefix": "[INST] ",
        "system_suffix": "\n\n",
        "user_prefix": "[INST] ",
        "user_suffix": " [/INST]",
        "assistant_prefix": " ",
        "assistant_suffix": "</s>",
        "stop": ["</s>", "[INST]"],
    },
    "alpaca": {
        "name": "Alpaca",
        "system_prefix": "",
        "system_suffix": "\n\n",
        "user_prefix": "### Instruction:\n",
        "user_suffix": "\n\n",
        "assistant_prefix": "### Response:\n",
        "assistant_suffix": "\n\n",
        "stop": ["### Instruction:", "### Response:"],
    },
    "vicuna": {
        "name": "Vicuna / Roleplay Transcript",
        "system_prefix": "",
        "system_suffix": "\n\n",
        "user_prefix": "{user}: ",
        "user_suffix": "\n",
        "assistant_prefix": "{char}: ",
        "assistant_suffix": "\n",
        "stop": ["\n{user}:", "\nYou:"],
    },
    "deepseek": {
        "name": "DeepSeek v2 / v3",
        "bos": "<｜begin▁of▁sentence｜>",
        "system_prefix": "",
        "system_suffix": "\n\n",
        "user_prefix": "<｜User｜>",
        "user_suffix": "",
        "assistant_prefix": "<｜Assistant｜>",
        "assistant_suffix": "<｜end▁of▁sentence｜>",
        "stop": ["<｜end▁of▁sentence｜>", "<｜User｜>"],
    },
    "raw": {
        "name": "Raw Plaintext",
        "system_prefix": "",
        "system_suffix": "\n\n",
        "user_prefix": "{user}: ",
        "user_suffix": "\n",
        "assistant_prefix": "{char}: ",
        "assistant_suffix": "\n",
        "stop": [],
    },
}


def list_instruct_templates() -> list[dict[str, str]]:
    return [{"id": k, "name": v["name"]} for k, v in INSTRUCT_TEMPLATES.items()]


def format_instruct_prompt(
    messages: list[dict[str, Any]],
    template_id: str = "chatml",
    *,
    char_name: str = "Assistant",
    user_name: str = "User",
) -> tuple[str, list[str]]:
    """Render structured messages into a single text-completion prompt + stop strings."""
    tpl = INSTRUCT_TEMPLATES.get(template_id, INSTRUCT_TEMPLATES["chatml"])
    chunks: list[str] = []
    if tpl.get("bos"):
        chunks.append(str(tpl["bos"]))

    def _fill(s: str) -> str:
        return s.replace("{user}", user_name or "User").replace("{char}", char_name or "Assistant")

    for m in messages:
        role = str(m.get("role") or "user")
        content = str(m.get("content") or "")
        if not content:
            continue
        if role == "system":
            chunks.append(f"{_fill(tpl['system_prefix'])}{content}{_fill(tpl['system_suffix'])}")
        elif role == "assistant":
            chunks.append(f"{_fill(tpl['assistant_prefix'])}{content}{_fill(tpl['assistant_suffix'])}")
        else:
            chunks.append(f"{_fill(tpl['user_prefix'])}{content}{_fill(tpl['user_suffix'])}")

    chunks.append(_fill(tpl["assistant_prefix"]))
    stops = [_fill(s) for s in (tpl.get("stop") or []) if s]
    return "".join(chunks), stops


__all__ = ["INSTRUCT_TEMPLATES", "list_instruct_templates", "format_instruct_prompt"]
