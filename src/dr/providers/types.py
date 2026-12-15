"""Provider primitives: error type, capability flags, and backend selection types."""

from __future__ import annotations

from dataclasses import dataclass


class LLMError(RuntimeError):
    def __init__(self, message: str, *, retryable: bool = False):
        super().__init__(message)
        self.retryable = retryable


@dataclass(frozen=True)
class Capabilities:
    """What a model/backend can do, so callers can adapt requests instead of guessing."""

    json_schema: bool = True
    reasoning: bool = True
    vision: bool = False
    max_context: int | None = None


@dataclass(frozen=True)
class BackendSpec:
    """A resolved endpoint target for one model role."""

    name: str
    base_url: str
    api_key_env: str
    json_schema: bool = True
    model: str | None = None
