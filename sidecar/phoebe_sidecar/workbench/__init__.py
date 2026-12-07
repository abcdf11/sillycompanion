"""SillyTavern-style Swiss-army-knife workbench subsystems."""

from .databank import build_chunk_records, chunk_text, search_databank
from .extensions import generate_image, translate_text
from .groups import pick_group_speaker
from .regex_engine import VALID_PLACEMENTS, apply_regex_scripts, normalize_regex_script
from .stscript import parse_pipeline, run_stscript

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
    "translate_text",
]
