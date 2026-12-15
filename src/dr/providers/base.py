"""ChatBackend protocol implemented by model provider backends."""

from __future__ import annotations

from typing import Any, Protocol, runtime_checkable

from .types import Capabilities


@runtime_checkable
class ChatBackend(Protocol):
    name: str
    base_url: str

    def capabilities(self, model: str | None = None) -> Capabilities: ...

    def chat(self, payload: dict[str, Any]) -> dict[str, Any]:
        """POST a chat completion request (with schema fallback) and return decoded JSON."""
        ...

    def embed(self, model: str, texts: list[str]) -> dict[str, Any]:
        """POST an embeddings request and return decoded JSON."""
        ...

    def models(self) -> list[str]: ...

    def health(self) -> dict[str, Any]: ...

    def loaded_context(self, model: str) -> int | None: ...

    def close(self) -> None: ...
