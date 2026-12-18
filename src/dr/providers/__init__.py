"""Model provider abstraction (OpenAI-compatible backends + per-role resolution)."""

from .base import ChatBackend
from .registry import (
    PRESET_BACKENDS,
    ROLE_NAMES,
    available_backends,
    create_backend,
    register_backend,
    resolve_spec,
)
from .types import BackendSpec, Capabilities, LLMError, with_schema_instruction

__all__ = [
    "BackendSpec",
    "Capabilities",
    "ChatBackend",
    "LLMError",
    "PRESET_BACKENDS",
    "ROLE_NAMES",
    "available_backends",
    "create_backend",
    "register_backend",
    "resolve_spec",
    "with_schema_instruction",
]
