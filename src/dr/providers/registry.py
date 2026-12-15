"""Provider registry: backend name -> factory and per-role backend resolution."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from .base import ChatBackend
from .openai import OpenAIBackend
from .types import BackendSpec, Capabilities, LLMError

ROLE_NAMES = ("planner", "extractor", "writer", "verifier", "embedder", "reranker")
PRESET_BACKENDS = ("openai", "lmstudio", "ollama", "vllm", "openrouter")


def _openai_factory(**kwargs: Any) -> ChatBackend:
    return OpenAIBackend(**kwargs)


_FACTORIES: dict[str, Callable[..., ChatBackend]] = {
    "openai": _openai_factory,
    "lmstudio": _openai_factory,
    "ollama": _openai_factory,
    "vllm": _openai_factory,
    "openrouter": _openai_factory,
}


def register_backend(name: str, factory: Callable[..., ChatBackend]) -> None:
    """Register a custom backend factory (used by plugins/tests)."""
    _FACTORIES[name.lower()] = factory


def available_backends() -> list[str]:
    return sorted(_FACTORIES)


def create_backend(name: str, **kwargs: Any) -> ChatBackend:
    """Build a backend; unknown names fall back to the OpenAI-compatible transport."""
    factory = _FACTORIES.get((name or "openai").lower(), _openai_factory)
    return factory(backend=name or "openai", **kwargs)


def resolve_spec(cfg: Any, *, model: str | None = None,
                 role: str | None = None) -> BackendSpec:
    """Resolve the endpoint for a role (or the role that owns ``model``).

    Flat role fields remain supported; a mapping form (`planner: {model, backend,
    base_url}`) is normalized into `role_overrides` by ModelsCfg before we get here.
    An override binds to its model id, so if two roles share a model they share an
    endpoint unless distinct model ids are configured.
    """
    overrides = getattr(cfg, "role_overrides", None) or {}
    chosen_role = role
    if chosen_role is None and model is not None:
        for candidate in ROLE_NAMES:
            if getattr(cfg, candidate, None) == model and candidate in overrides:
                chosen_role = candidate
                break
    resolved_model = model
    if chosen_role is not None and resolved_model is None:
        resolved_model = getattr(cfg, chosen_role, None)
    override = overrides.get(chosen_role) if chosen_role else None

    def pick(field: str, default: Any) -> Any:
        if override is not None:
            value = getattr(override, field, None)
            if value is not None:
                return value
        return default

    return BackendSpec(
        name=str(pick("backend", getattr(cfg, "backend", "openai") or "openai")),
        base_url=str(pick("base_url", getattr(cfg, "base_url", "http://127.0.0.1:1234/v1"))),
        api_key_env=str(pick("api_key_env", getattr(cfg, "api_key_env", "") or "")),
        json_schema=bool(pick("json_schema", getattr(cfg, "json_schema", True))),
        model=resolved_model,
    )


__all__ = [
    "Capabilities",
    "ChatBackend",
    "LLMError",
    "PRESET_BACKENDS",
    "ROLE_NAMES",
    "available_backends",
    "create_backend",
    "register_backend",
    "resolve_spec",
]
