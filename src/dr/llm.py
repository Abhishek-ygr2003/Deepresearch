"""Model client facade: chat, strict json_schema, embeddings, token estimates.

Provider-specific transport lives in `dr.providers`; this module keeps the stable
LLM API used by the pipeline (retry policy, budget reservations, truncation salvage).
"""

from __future__ import annotations

import hashlib
import json
import math
import re
import time
from contextlib import suppress
from typing import Any

from .config import ModelsCfg
from .providers import ChatBackend, LLMError, create_backend, resolve_spec
from .telemetry import span

CHARS_PER_TOKEN = 4.0
TRANSIENT_DELAYS_S = (3.0, 6.0, 10.0, 15.0)


def est_tokens(text: str) -> int:
    return max(1, int(math.ceil(len(text) / CHARS_PER_TOKEN)))


def _strip_fences(text: str) -> str:
    text = text.strip()
    if text.startswith("```"):
        text = re.sub(r"^```[a-zA-Z]*\s*", "", text)
        text = re.sub(r"\s*```$", "", text)
    return text.strip()


def _meta(reply: dict[str, Any]) -> dict[str, Any]:
    return {"finish": reply.get("finish", ""), "usage": reply.get("usage", {})}


def extract_json(text: str) -> Any:
    """Best-effort JSON out of a model reply, including one with prose around it."""
    candidate = _strip_fences(text)
    for attempt in (candidate, candidate[candidate.find("{"): candidate.rfind("}") + 1]):
        if not attempt:
            continue
        try:
            return json.loads(attempt)
        except json.JSONDecodeError:
            continue
    raise LLMError(f"model did not return JSON: {text[:400]!r}")


def extract_json_array_prefix(text: str, key: str) -> dict[str, list[dict[str, Any]]]:
    """Recover complete objects from a JSON array truncated at the model output limit."""
    candidate = _strip_fences(text)
    root = candidate.find("{")
    if root < 0:
        raise LLMError("truncated model reply has no JSON object")
    match = re.search(rf'"{re.escape(key)}"\s*:\s*\[', candidate[root:])
    if not match:
        raise LLMError(f"truncated model reply has no {key!r} array")

    decoder = json.JSONDecoder()
    position = root + match.end()
    items: list[dict[str, Any]] = []
    while position < len(candidate):
        while position < len(candidate) and candidate[position] in " \t\r\n,":
            position += 1
        if position >= len(candidate) or candidate[position] == "]":
            break
        try:
            item, end = decoder.raw_decode(candidate, position)
        except json.JSONDecodeError:
            break
        if not isinstance(item, dict):
            break
        items.append(item)
        position = end
    return {key: items}


class LLM:
    """Facade over one or more provider backends (one endpoint per configured role)."""

    def __init__(self, cfg: ModelsCfg, gate: Any | None = None, *,
                 cache: Any | None = None, cache_enabled: bool = True):
        self.cfg = cfg
        self.gate = gate
        self.cache = cache if cache_enabled else None
        self.cache_stats: dict[str, int] = {
            "llm_hits": 0,
            "llm_misses": 0,
            "embedding_hits": 0,
            "embedding_misses": 0,
            "embedding_texts_cached": 0,
            "embedding_texts_requested": 0,
        }
        self._backends: dict[tuple[Any, ...], ChatBackend] = {}
        default = resolve_spec(cfg)
        self._default = self._backend_for_spec(default)
        # Kept for compatibility with callers/tests that inspect the default client.
        self._client = getattr(self._default, "_client", None)

    def cache_report(self) -> dict[str, int]:
        return dict(self.cache_stats)

    @staticmethod
    def _cache_key(backend: ChatBackend, payload: dict[str, Any]) -> str:
        material = {
            "v": 1,
            "base_url": backend.base_url,
            "backend": getattr(backend, "backend", backend.name),
            "payload": payload,
        }
        encoded = json.dumps(material, sort_keys=True, ensure_ascii=False, default=str)
        return hashlib.sha256(encoded.encode("utf-8")).hexdigest()

    def _new_backend(self, spec: Any) -> ChatBackend:
        return create_backend(
            spec.name,
            base_url=spec.base_url,
            api_key_env=spec.api_key_env,
            request_timeout_s=self.cfg.request_timeout_s,
            json_schema=spec.json_schema,
            context_window=self.cfg.context_window,
        )

    def _backend_for_spec(self, spec: Any) -> ChatBackend:
        key = (spec.name, spec.base_url, spec.api_key_env, spec.json_schema)
        backend = self._backends.get(key)
        if backend is None:
            backend = self._new_backend(spec)
            self._backends[key] = backend
        return backend

    def _backend_for(self, model: str | None) -> ChatBackend:
        spec = resolve_spec(self.cfg, model=model)
        return self._backend_for_spec(spec)

    def capabilities(self, model: str | None = None) -> Any:
        return self._backend_for(model).capabilities(model)

    def close(self) -> None:
        seen: set[int] = set()
        for backend in self._backends.values():
            if id(backend) in seen:
                continue
            seen.add(id(backend))
            backend.close()

    def _scrub(self, text: object) -> str:
        scrub = getattr(self._default, "_scrub", None)
        if callable(scrub):
            return str(scrub(text))
        return str(text)

    # ---------------- discovery ----------------
    def models(self) -> list[str]:
        return self._default.models()

    def has_model(self, name: str) -> bool:
        try:
            return name in self.models()
        except LLMError:
            return False

    def loaded_context(self, model: str) -> int | None:
        """The context the model is actually loaded with - not the context it could have."""
        return self._backend_for(model).loaded_context(model)

    def health(self) -> dict[str, Any]:
        return self._default.health()

    # ---------------- chat ----------------
    def chat(
        self,
        model: str,
        messages: list[dict[str, str]],
        *,
        schema: dict[str, Any] | None = None,
        schema_name: str = "result",
        max_tokens: int = 900,
        temperature: float | None = None,
        phase: str = "?",
        retry_on_length: bool = True,
        reasoning_effort: str | None = None,
    ) -> dict[str, Any]:
        est_in = sum(est_tokens(m.get("content", "")) for m in messages)
        backend = self._backend_for(model)
        caps = backend.capabilities(model)

        payload: dict[str, Any] = {
            "model": model,
            "messages": messages,
            "temperature": self.cfg.temperature if temperature is None else temperature,
            "max_tokens": max_tokens,
            "stream": False,
        }
        if reasoning_effort is not None:
            payload["reasoning_effort"] = reasoning_effort
        if schema:
            if caps.json_schema:
                payload["response_format"] = {
                    "type": "json_schema",
                    "json_schema": {"name": schema_name, "strict": True, "schema": schema},
                }
            else:
                payload["messages"] = [
                    *messages,
                    {
                        "role": "system",
                        "content": (
                            "Return only JSON that validates against this schema, no prose:\n"
                            + json.dumps(schema)
                        ),
                    },
                ]

        cache_key = None
        if self.cache is not None:
            cache_key = self._cache_key(backend, payload)
            cached = self.cache.cache_get_llm(cache_key)
            if isinstance(cached, dict) and isinstance(cached.get("text"), str):
                self.cache_stats["llm_hits"] += 1
                return {
                    "text": cached["text"],
                    "usage": cached.get("usage") or {},
                    "wall_ms": 0,
                    "finish": cached.get("finish") or "stop",
                    "model": cached.get("model") or model,
                    "cached": True,
                }
            self.cache_stats["llm_misses"] += 1

        content, finish, wall_ms = "", "", 0
        usage: dict[str, Any] = {}
        for _attempt in range(2):
            reservation = None
            if self.gate:
                reservation = self.gate.check_llm(est_in, int(payload["max_tokens"]), phase)
            try:
                started = time.perf_counter()
                with span("gen_ai.chat", {
                    "gen_ai.operation.name": "chat",
                    "gen_ai.request.model": model,
                    "deepresearch.phase": phase,
                    "gen_ai.usage.input_tokens_estimated": est_in,
                    "gen_ai.request.max_tokens": int(payload["max_tokens"]),
                }) as trace_span:
                    data = self._post_chat_retry(payload)
                    if trace_span is not None:
                        usage_data = data.get("usage") or {}
                        trace_span.set_attribute(
                            "gen_ai.usage.input_tokens",
                            int(usage_data.get("prompt_tokens") or est_in),
                        )
                        trace_span.set_attribute(
                            "gen_ai.usage.output_tokens",
                            int(usage_data.get("completion_tokens") or 0),
                        )
                elapsed = int((time.perf_counter() - started) * 1000)
                wall_ms += elapsed
                choice = (data.get("choices") or [{}])[0]
                content = choice.get("message", {}).get("content") or ""
                finish = choice.get("finish_reason") or ""
                usage = data.get("usage") or {}
                recorded_in = int(usage.get("prompt_tokens") or est_in)
                recorded_out = int(usage.get("completion_tokens") or est_tokens(content))
                if self.gate:
                    self.gate.record_llm(model, recorded_in, recorded_out, elapsed, phase)
                    self.gate.release(reservation)
                    reservation = None
            finally:
                if self.gate and reservation is not None:
                    self.gate.release(reservation)
            # reasoning models burn the completion budget thinking: one retry with headroom
            if retry_on_length and finish == "length" and int(payload["max_tokens"]) < 8192:
                payload["max_tokens"] = min(int(payload["max_tokens"]) * 2, 8192)
                continue
            if content.strip():
                break
            break
        if not content.strip():
            raise LLMError(
                f"{model} returned no content (finish_reason={finish or 'unknown'}, "
                f"max_tokens={payload['max_tokens']})"
            )
        result = {"text": content, "usage": usage, "wall_ms": wall_ms, "finish": finish,
                  "model": data.get("model", model)}
        if self.cache is not None and cache_key is not None and finish != "length":
            with suppress(Exception):  # cache is an optimization, never fatal
                self.cache.cache_put_llm(cache_key, model, result)
        return result

    def _post_chat_retry(self, payload: dict[str, Any]) -> dict[str, Any]:
        """Retry when the backend is reloading a model or briefly returns 5xx."""
        for delay in (*TRANSIENT_DELAYS_S, None):
            try:
                return self._post_chat(payload)
            except LLMError as exc:
                if not exc.retryable or delay is None:
                    raise
                time.sleep(delay)
        raise AssertionError("unreachable")

    def _post_chat(self, payload: dict[str, Any]) -> dict[str, Any]:
        backend = self._backend_for(payload.get("model"))
        return backend.chat(payload)

    def structured(
        self,
        model: str,
        system: str,
        user: str,
        schema: dict[str, Any],
        *,
        schema_name: str = "result",
        max_tokens: int = 900,
        phase: str = "?",
        with_meta: bool = False,
        retry_on_length: bool = True,
        partial_array_key: str | None = None,
        reasoning_effort: str | None = None,
    ) -> Any:
        """Parsed JSON. With `with_meta` the caller also gets finish_reason/usage, so it can
        tell a complete answer from one the model ran out of budget on."""
        messages = [{"role": "system", "content": system}, {"role": "user", "content": user}]
        first = self.chat(model, messages, schema=schema, schema_name=schema_name,
                          max_tokens=max_tokens, phase=phase, retry_on_length=retry_on_length,
                          reasoning_effort=reasoning_effort)
        try:
            parsed, meta = extract_json(first["text"]), _meta(first)
        except LLMError as exc:
            if partial_array_key and first.get("finish") == "length":
                try:
                    parsed = extract_json_array_prefix(first["text"], partial_array_key)
                except LLMError:
                    raise exc from None
                meta = _meta(first)
                return (parsed, meta) if with_meta else parsed
            if not retry_on_length and first.get("finish") == "length":
                raise
            retry_messages = messages + [
                {"role": "assistant", "content": first["text"][:2000]},
                {"role": "user", "content": f"That was not valid JSON ({exc}). Reply with JSON only."},
            ]
            second = self.chat(model, retry_messages, schema=schema, schema_name=schema_name,
                               max_tokens=max_tokens, phase=phase,
                               reasoning_effort=reasoning_effort)
            parsed, meta = extract_json(second["text"]), _meta(second)
        return (parsed, meta) if with_meta else parsed

    # ---------------- embeddings ----------------
    def embed(self, texts: list[str], model: str | None = None) -> list[list[float]]:
        if not texts:
            return []
        model = model or self.cfg.embedder
        backend = self._backend_for(model)
        hashes = [hashlib.sha256(text.encode("utf-8", errors="replace")).hexdigest()
                  for text in texts]
        cached: dict[str, list[float]] = {}
        if self.cache is not None:
            self.cache_stats["embedding_texts_requested"] += len(texts)
            cached = self.cache.cache_get_embeddings(model, list(dict.fromkeys(hashes)))
            if cached:
                self.cache_stats["embedding_hits"] += 1
                self.cache_stats["embedding_texts_cached"] += sum(
                    1 for digest in hashes if digest in cached
                )
        missing_indices = [i for i, digest in enumerate(hashes) if digest not in cached]
        if missing_indices:
            self.cache_stats["embedding_misses"] += 1
            missing_texts = [texts[i] for i in missing_indices]
            reservation = None
            if self.gate:
                reservation = self.gate.check_llm(
                    sum(est_tokens(t) for t in missing_texts), 0, "embed"
                )
            try:
                started = time.perf_counter()
                with span("gen_ai.embeddings", {
                    "gen_ai.operation.name": "embeddings",
                    "gen_ai.request.model": model,
                    "gen_ai.request.batch_size": len(missing_texts),
                }):
                    data = backend.embed(model, missing_texts)
                wall_ms = int((time.perf_counter() - started) * 1000)
                usage = data.get("usage") or {}
                if self.gate:
                    self.gate.record_llm(
                        model, int(usage.get("prompt_tokens") or 0), 0, wall_ms, "embed"
                    )
                items = sorted(data.get("data", []), key=lambda d: d.get("index", 0))
                vectors = [list(map(float, item["embedding"])) for item in items]
                if len(vectors) != len(missing_texts):
                    raise LLMError(
                        f"embeddings returned {len(vectors)} vectors for "
                        f"{len(missing_texts)} inputs"
                    )
                new_items: dict[str, list[float]] = {}
                for digest, vector in zip(
                    (hashes[i] for i in missing_indices), vectors, strict=True
                ):
                    cached[digest] = vector
                    new_items[digest] = vector
                if self.cache is not None and new_items:
                    with suppress(Exception):  # cache is best-effort
                        self.cache.cache_put_embeddings(model, new_items)
            finally:
                if self.gate and reservation is not None:
                    self.gate.release(reservation)
        return [cached[digest] for digest in hashes]
