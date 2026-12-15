"""OpenAI-compatible backend: LM Studio, vLLM, Ollama, OpenRouter, and custom APIs."""

from __future__ import annotations

import json
import os
import time
from typing import Any

import httpx

from .types import Capabilities, LLMError


class OpenAIBackend:
    name = "openai"
    display_name = "model endpoint"

    def __init__(
        self,
        *,
        base_url: str,
        api_key_env: str = "",
        backend: str = "openai",
        request_timeout_s: float = 300.0,
        json_schema: bool = True,
        context_window: int = 16384,
        transport: httpx.BaseTransport | None = None,
    ):
        self.base_url = base_url.rstrip("/")
        self.backend = backend or "openai"
        self.api_key_env = api_key_env or ""
        self.label = {
            "lmstudio": "LM Studio",
            "ollama": "Ollama",
            "vllm": "vLLM",
            "openai": "OpenAI-compatible endpoint",
        }.get(self.backend, self.backend or "model endpoint")
        self._json_schema = json_schema
        self._context_window = context_window
        headers = {"Content-Type": "application/json"}
        api_key = os.environ.get(api_key_env, "").strip() if api_key_env else ""
        self._secret = api_key
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"
        self._client = httpx.Client(
            base_url=self.base_url,
            timeout=httpx.Timeout(request_timeout_s, connect=10.0),
            headers=headers,
            transport=transport,
        )

    def close(self) -> None:
        self._client.close()

    def _scrub(self, text: object) -> str:
        """Never let a configured API key leak through a reflected error response."""
        message = str(text)
        if self._secret:
            message = message.replace(self._secret, "[redacted]")
        return message

    def capabilities(self, model: str | None = None) -> Capabilities:
        return Capabilities(
            json_schema=self._json_schema,
            reasoning=True,
            vision=False,
            max_context=self._context_window,
        )

    # ---------------- discovery ----------------
    def models(self) -> list[str]:
        try:
            r = self._client.get("/models")
            r.raise_for_status()
        except httpx.HTTPError as exc:
            raise LLMError(
                self._scrub(
                    f"model endpoint not reachable at {self.base_url}"
                    f" ({self.backend}): {exc}"
                )
            ) from exc
        return [m.get("id", "") for m in r.json().get("data", [])]

    def loaded_context(self, model: str) -> int | None:
        """The context the model is actually loaded with, not the context it could have."""
        if self.backend != "lmstudio":
            return None
        base = self.base_url
        if base.endswith("/v1"):
            base = base[:-3]
        try:
            r = httpx.get(f"{base}/api/v0/models", timeout=5.0)
            r.raise_for_status()
            for item in r.json().get("data", []):
                if item.get("id") == model:
                    return int(item.get("loaded_context_length") or 0) or None
        except (httpx.HTTPError, ValueError, TypeError):
            return None
        return None

    def health(self) -> dict[str, Any]:
        started = time.perf_counter()
        models = self.models()
        return {"ok": True, "models": models, "ms": int((time.perf_counter() - started) * 1000)}

    # ---------------- chat ----------------
    def chat(self, payload: dict[str, Any]) -> dict[str, Any]:
        request = dict(payload)
        # Some OpenAI-compatible servers (older Ollama/local templates) reject
        # response_format json_schema. Retry once with the schema as a system instruction.
        try:
            r = self._client.post("/chat/completions", json=request)
            if r.status_code == 400 and "response_format" in request:
                fallback = dict(request)
                fallback.pop("response_format", None)
                schema = request["response_format"]["json_schema"]["schema"]
                fallback["messages"] = [
                    *request["messages"],
                    {
                        "role": "system",
                        "content": (
                            "Return only JSON that validates against this schema, no prose:\n"
                            + json.dumps(schema)
                        ),
                    },
                ]
                r = self._client.post("/chat/completions", json=fallback)
            r.raise_for_status()
            return r.json()
        except httpx.HTTPStatusError as exc:
            snippet = self._scrub(exc.response.text[:400])
            status = exc.response.status_code
            raise LLMError(
                f"{status} from {self.label}: {snippet}",
                retryable=status >= 500 or status == 429,
            ) from exc
        except httpx.HTTPError as exc:
            raise LLMError(
                self._scrub(f"{self.label} request failed: {exc}"), retryable=True
            ) from exc

    # ---------------- embeddings ----------------
    def embed(self, model: str, texts: list[str]) -> dict[str, Any]:
        try:
            r = self._client.post("/embeddings", json={"model": model, "input": texts})
            r.raise_for_status()
        except httpx.HTTPStatusError as exc:
            raise LLMError(
                self._scrub(
                    f"embeddings {exc.response.status_code}: {exc.response.text[:300]}"
                )
            ) from exc
        except httpx.HTTPError as exc:
            raise LLMError(self._scrub(f"embeddings request failed: {exc}")) from exc
        return r.json()
