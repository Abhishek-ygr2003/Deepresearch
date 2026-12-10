"""LM Studio client: chat, strict json_schema, embeddings, token estimates."""

from __future__ import annotations

import json
import math
import re
import time
from typing import Any

import httpx

from .config import ModelsCfg

CHARS_PER_TOKEN = 4.0


def est_tokens(text: str) -> int:
    return max(1, int(math.ceil(len(text) / CHARS_PER_TOKEN)))


class LLMError(RuntimeError):
    pass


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


class LLM:
    def __init__(self, cfg: ModelsCfg, gate: Any | None = None):
        self.cfg = cfg
        self.gate = gate
        self._client = httpx.Client(
            base_url=cfg.base_url.rstrip("/"),
            timeout=httpx.Timeout(cfg.request_timeout_s, connect=10.0),
            headers={"Content-Type": "application/json"},
        )

    def close(self) -> None:
        self._client.close()

    # ---------------- discovery ----------------
    def models(self) -> list[str]:
        try:
            r = self._client.get("/models")
            r.raise_for_status()
        except httpx.HTTPError as exc:
            raise LLMError(f"LM Studio not reachable at {self.cfg.base_url}: {exc}") from exc
        return [m.get("id", "") for m in r.json().get("data", [])]

    def has_model(self, name: str) -> bool:
        try:
            return name in self.models()
        except LLMError:
            return False

    def loaded_context(self, model: str) -> int | None:
        """The context the model is actually loaded with — not the context it could have."""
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
    ) -> dict[str, Any]:
        est_in = sum(est_tokens(m.get("content", "")) for m in messages)

        payload: dict[str, Any] = {
            "model": model,
            "messages": messages,
            "temperature": self.cfg.temperature if temperature is None else temperature,
            "max_tokens": max_tokens,
            "stream": False,
        }
        if schema:
            payload["response_format"] = {
                "type": "json_schema",
                "json_schema": {"name": schema_name, "strict": True, "schema": schema},
            }

        content, usage, finish, wall_ms = "", {}, "", 0
        for _attempt in range(2):
            if self.gate:
                self.gate.check_llm(est_in, int(payload["max_tokens"]), phase)
            started = time.perf_counter()
            data = self._post_chat(payload)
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
            if content.strip():
                break
            # reasoning models burn the completion budget thinking: one retry with headroom
            if finish == "length" and int(payload["max_tokens"]) < 8192:
                payload["max_tokens"] = min(int(payload["max_tokens"]) * 2, 8192)
                continue
            break
        if not content.strip():
            raise LLMError(
                f"{model} returned no content (finish_reason={finish or 'unknown'}, "
                f"max_tokens={payload['max_tokens']})"
            )
        return {"text": content, "usage": usage, "wall_ms": wall_ms, "finish": finish,
                "model": data.get("model", model)}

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
            snippet = exc.response.text[:400]
            raise LLMError(f"{exc.response.status_code} from LM Studio: {snippet}") from exc
        except httpx.HTTPError as exc:
            raise LLMError(f"LM Studio request failed: {exc}") from exc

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
    ) -> Any:
        """Parsed JSON. With `with_meta` the caller also gets finish_reason/usage, so it can
        tell a complete answer from one the model ran out of budget on."""
        messages = [{"role": "system", "content": system}, {"role": "user", "content": user}]
        first = self.chat(model, messages, schema=schema, schema_name=schema_name,
                          max_tokens=max_tokens, phase=phase)
        try:
            parsed, meta = extract_json(first["text"]), _meta(first)
        except LLMError as exc:
            if self.gate:
                self.gate.check_llm(est_tokens(user), max_tokens, phase)
            retry_messages = messages + [
                {"role": "assistant", "content": first["text"][:2000]},
                {"role": "user", "content": f"That was not valid JSON ({exc}). Reply with JSON only."},
            ]
            second = self.chat(model, retry_messages, schema=schema, schema_name=schema_name,
                               max_tokens=max_tokens, phase=phase)
            parsed, meta = extract_json(second["text"]), _meta(second)
        return (parsed, meta) if with_meta else parsed

    # ---------------- embeddings ----------------
    def embed(self, texts: list[str], model: str | None = None) -> list[list[float]]:
        if not texts:
            return []
        model = model or self.cfg.embedder
        if self.gate:
            self.gate.check_llm(sum(est_tokens(t) for t in texts), 0, "embed")
        started = time.perf_counter()
        try:
            r = self._client.post("/embeddings", json={"model": model, "input": texts})
            r.raise_for_status()
        except httpx.HTTPStatusError as exc:
            raise LLMError(f"embeddings {exc.response.status_code}: {exc.response.text[:300]}") from exc
        except httpx.HTTPError as exc:
            raise LLMError(f"embeddings request failed: {exc}") from exc
        wall_ms = int((time.perf_counter() - started) * 1000)
        data = r.json()
        usage = data.get("usage") or {}
        if self.gate:
            self.gate.record_llm(model, int(usage.get("prompt_tokens") or 0), 0, wall_ms, "embed")
        items = sorted(data.get("data", []), key=lambda d: d.get("index", 0))
        return [list(map(float, item["embedding"])) for item in items]
