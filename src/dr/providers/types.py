"""Provider primitives: error type, capability flags, and backend selection types."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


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


def with_schema_instruction(
    messages: list[dict[str, str]], schema: dict[str, Any]
) -> list[dict[str, str]]:
    """Add the JSON-schema instruction to the leading system block.

    Some chat templates (for example Groot in LM Studio) reject a system message that
    appears after a user message. Merge the instruction into the last leading system
    message, or add one at the start when the conversation has no system message.
    """
    instruction = (
        "Return only JSON that validates against this schema, no prose:\n"
        + __import__("json").dumps(schema)
    )
    updated = [dict(message) for message in messages]
    index = 0
    while index < len(updated) and updated[index].get("role") == "system":
        index += 1
    if index:
        updated[index - 1]["content"] = (
            str(updated[index - 1].get("content", "")).rstrip()
            + "\n\n"
            + instruction
        )
    else:
        updated.insert(0, {"role": "system", "content": instruction})
    return updated
