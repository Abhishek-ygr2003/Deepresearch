"""LM Studio client: chat, strict json_schema, embeddings, token estimates."""

from __future__ import annotations

import json
import math
import os
import re
import time
from typing import Any

import httpx

from .config import ModelsCfg
from .telemetry import span

CHARS_PER_TOKEN = 4.0
TRANSIENT_DELAYS_S = (3.0, 6.0, 10.0, 15.0)


def est_tokens(text: str) -> int:
    return max(1, int(math.ceil(len(text) / CHARS_PER_TOKEN)))


class LLMError(RuntimeError):
    def __init__(self, message: str, *, retryable: bool = False):
        super().__init__(message)
        self.retryable = retryable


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
    def __init__(self, cfg: ModelsCfg, gate: Any | None = None):
        self.cfg = cfg
        self.gate = gate
        headers = {"Content-Type": "application/json"}
        api_key = os.environ.get(cfg.api_key_env, "").strip() if cfg.api_key_env else ""
        self._secret = api_key
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"
        self._client = httpx.Client(
            base_url=cfg.base_url.rstrip("/"),
            timeout=httpx.Timeout(cfg.request_timeout_s, connect=10.0),
            headers=headers,
        )

    def close(self) -> None:
        self._client.close()

    def _scrub(self, text: object) -> str:
        """Never let a configured API key leak through a reflected error response."""
        message = str(text)
        if self._secret:
            message = message.replace(self._secret, "[redacted]")
        return message

    # ---------------- discovery ----------------
    def models(self) -> list[str]:
        try:
            r = self._client.get("/models")
            r.raise_for_status()
        except httpx.HTTPError as exc:
            raise LLMError(
                self._scrub(
                    f"model endpoint not reachable at {self.cfg.base_url} "
                    f"({self.cfg.backend}): {exc}"
                )
            ) from exc
        return [m.get("id", "") for m in r.json().get("data", [])]

    def has_model(self, name: str) -> bool:
        try:
            return name in self.models()
        except LLMError:
            return False

    def loaded_context(self, model: str) -> int | None:
        """The context the model is actually loaded with — not the context it could have."""
        if self.cfg.backend != "lmstudio":
            return None
        base = self.cfg.base_url.rstrip("/")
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
            payload["response_format"] = {
                "type": "json_schema",
                "json_schema": {"name": schema_name, "strict": True, "schema": schema},
            }

        content, usage, finish, wall_ms = "", {}, "", 0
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
        return {"text": content, "usage": usage, "wall_ms": wall_ms, "finish": finish,
                "model": data.get("model", model)}

    def _post_chat_retry(self, payload: dict[str, Any]) -> dict[str, Any]:
        """Retry when LM Studio is reloading a model or briefly returns 5xx."""
        for delay in (*TRANSIENT_DELAYS_S, None):
            try:
                return self._post_chat(payload)
            except LLMError as exc:
                if not exc.retryable or delay is None:
                    raise
                time.sleep(delay)
        raise AssertionError("unreachable")

    def _post_chat(self, payload: dict[str, Any]) -> dict[str, Any]:
        try:
            r = self._client.post("/chat/completions", json=payload)
            if r.status_code == 400 and "response_format" in payload:
                # some local templates reject json_schema: retry once as plain JSON output
                fallback = dict(payload)
                fallback.pop("response_format", None)
                schema = payload["response_format"]["json_schema"]["schema"]
                fallback["messages"] = [
                    *payload["messages"],
                    {"role": "system",
                     "content": "Return only JSON that validates against this schema, no prose:\n"
                                + json.dumps(schema)},
                ]
                r = self._client.post("/chat/completions", json=fallback)
            r.raise_for_status()
            return r.json()
        except httpx.HTTPStatusError as exc:
            snippet = self._scrub(exc.response.text[:400])
            status = exc.response.status_code
            raise LLMError(
                f"{status} from LM Studio: {snippet}",
                retryable=status >= 500 or status == 429,
            ) from exc
        except httpx.HTTPError as exc:
            raise LLMError(
                self._scrub(f"LM Studio request failed: {exc}"), retryable=True
            ) from exc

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
                    raise exc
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
        reservation = None
        if self.gate:
            reservation = self.gate.check_llm(sum(est_tokens(t) for t in texts), 0, "embed")
        try:
            started = time.perf_counter()
            try:
                with span("gen_ai.embeddings", {
                    "gen_ai.operation.name": "embeddings",
                    "gen_ai.request.model": model,
                    "gen_ai.request.batch_size": len(texts),
                }):
                    r = self._client.post("/embeddings", json={"model": model, "input": texts})
                    r.raise_for_status()
            except httpx.HTTPStatusError as exc:
                raise LLMError(
                    self._scrub(
                        f"embeddings {exc.response.status_code}: "
                        f"{exc.response.text[:300]}"
                    )
                ) from exc
            except httpx.HTTPError as exc:
                raise LLMError(self._scrub(f"embeddings request failed: {exc}")) from exc
            wall_ms = int((time.perf_counter() - started) * 1000)
            data = r.json()
            usage = data.get("usage") or {}
            if self.gate:
                self.gate.record_llm(
                    model, int(usage.get("prompt_tokens") or 0), 0, wall_ms, "embed"
                )
            items = sorted(data.get("data", []), key=lambda d: d.get("index", 0))
            return [list(map(float, item["embedding"])) for item in items]
        finally:
            if self.gate and reservation is not None:
                self.gate.release(reservation)
