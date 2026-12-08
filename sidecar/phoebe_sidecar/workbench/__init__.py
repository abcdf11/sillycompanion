"""SillyTavern-style Swiss-army-knife workbench subsystems."""

from .databank import build_chunk_records, chunk_text, search_databank
from .extensions import build_scene_image_prompt, discover_image_models, generate_image, render_comfy_workflow, translate_text
from .groups import pick_group_speaker
from .regex_engine import VALID_PLACEMENTS, apply_regex_scripts, normalize_regex_script
from .stscript import parse_pipeline, run_stscript
from .vision import (
    MAX_ATTACHMENT_BYTES,
    caption_image,
    encode_image_data_url,
    is_vision_unsupported_error,
    resolve_media_path,
    sanitize_wire_for_preview,
    save_attachment,
)

__all__ = [
    "VALID_PLACEMENTS",
    "apply_regex_scripts",
    "normalize_regex_script",
    "parse_pipeline",
    "run_stscript",
    "pick_group_speaker",
    "chunk_text",
    "build_chunk_records",
    "search_databank",
    "generate_image",
    "discover_image_models",
    "build_scene_image_prompt",
    "render_comfy_workflow",
    "translate_text",
    "MAX_ATTACHMENT_BYTES",
    "save_attachment",
    "resolve_media_path",
    "encode_image_data_url",
    "caption_image",
    "is_vision_unsupported_error",
    "sanitize_wire_for_preview",
]
