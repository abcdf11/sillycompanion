"""Direct backends, model-family presets, and Text Completion formatting."""

from .catalog import MODEL_PRESETS, PROVIDER_CATALOG
from .instruct import INSTRUCT_TEMPLATES, format_instruct_prompt, list_instruct_templates
from .text_completion import list_backend_models, stream_text_completion

__all__ = [
    "PROVIDER_CATALOG",
    "MODEL_PRESETS",
    "INSTRUCT_TEMPLATES",
    "list_instruct_templates",
    "format_instruct_prompt",
    "list_backend_models",
    "stream_text_completion",
]
