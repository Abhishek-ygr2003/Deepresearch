"""In-process OpenAI-compatible fake model server for tests and fault injection.

Runs on loopback with the standard library only.  Start it in a test, point
``models.base_url`` at ``server.base_url``, and script responses per route:

    server.script("writer", "first reply", {"status": 500, "body": "reloading"})
    server.handle("claims", lambda payload, count: json.dumps({"claims": []}))

Routes are matched by the JSON-schema name in ``response_format``, then by model id,
then by a substring marker found in the serialized chat payload.  Callbacks receive the
decoded request payload and the per-route request count, and may return a ``Reply``, a
string content, or a dict spec.  Embeddings are deterministic hashed bag-of-words
vectors so retrieval/ranking tests are stable offline.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import urlsplit

_TOKEN = re.compile(r"[a-z0-9]+")


@dataclass
class Reply:
    """One scripted HTTP reply for a chat or embedding request."""

    content: str = ""
    finish_reason: str = "stop"
    usage: dict[str, int] | None = None
    status: int = 200
    delay: float = 0.0
    body: Any | None = None
    headers: dict[str, str] = field(default_factory=dict)


def deterministic_embedding(text: str, dim: int = 32) -> list[float]:
    """Stable bag-of-words vector: identical text always gets the same vector."""
    vector = [0.0] * dim
    for token in _TOKEN.findall((text or "").lower()):
        digest = hashlib.sha256(token.encode("utf-8")).digest()
        slot = int.from_bytes(digest[:4], "big") % dim
        vector[slot] += 1.0 if digest[4] % 2 == 0 else -1.0
    norm = math.sqrt(sum(value * value for value in vector))
    if not norm:
        vector[0] = 1.0
        norm = 1.0
    return [round(value / norm, 6) for value in vector]


def _normalize_reply(spec: Any) -> Reply:
    if isinstance(spec, Reply):
        return spec
    if isinstance(spec, str):
        return Reply(content=spec)
    if isinstance(spec, dict):
        if "choices" in spec:
            return Reply(body=spec)
        known = {"content", "finish_reason", "usage", "status", "delay", "body", "headers"}
        unknown = set(spec) - known
        if unknown:
            raise TypeError(f"unknown reply keys: {sorted(unknown)}")
        return Reply(**spec)
    raise TypeError(f"unsupported reply spec: {type(spec)!r}")


class _HTTPServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True


class FakeModelServer:
    """Threaded loopback HTTP server implementing the OpenAI endpoints used by dr."""

    def __init__(
        self,
        models: list[str] | None = None,
        *,
        host: str = "127.0.0.1",
        embedding_dim: int = 32,
        loaded_context: int = 8192,
    ):
        self.models = list(models or [
            "fake-planner",
            "fake-extractor",
            "fake-verifier",
            "fake-writer",
            "fake-embedder",
        ])
        self.host = host
        self.embedding_dim = embedding_dim
        self.loaded_context = loaded_context
        self.requests: list[dict[str, Any]] = []
        self.embedding_requests: list[dict[str, Any]] = []
        self.embedding_faults: list[Any] = []
        self._scripts: dict[str, list[Any]] = {}
        self._handlers: dict[str, Callable[[dict[str, Any], int], Any]] = {}
        self._counts: dict[str, int] = {}
        self._lock = threading.Lock()
        self._httpd: _HTTPServer | None = None
        self._thread: threading.Thread | None = None
        self._base_url = ""

    # ---------------- scripting ----------------
    def script(self, route: str, *items: Any) -> None:
        """Queue one-shot replies for a route (schema name, model id, or prompt marker)."""
        with self._lock:
            self._scripts.setdefault(route, []).extend(items)

    def handle(self, route: str, callback: Callable[[dict[str, Any], int], Any]) -> None:
        """Register a persistent callback for a route, used when no queued reply is left."""
        with self._lock:
            self._handlers[route] = callback

    def script_embeddings(self, *items: Any) -> None:
        with self._lock:
            self.embedding_faults.extend(items)

    # ---------------- lifecycle ----------------
    @property
    def base_url(self) -> str:
        if not self._base_url:
            raise RuntimeError("server is not started")
        return self._base_url

    def start(self) -> FakeModelServer:
        owner = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
                return None

            def _send_json(self, status: int, payload: Any,
                           headers: dict[str, str] | None = None) -> None:
                if isinstance(payload, (bytes, bytearray)):
                    body = bytes(payload)
                    content_type = "application/octet-stream"
                elif isinstance(payload, str):
                    body = payload.encode("utf-8")
                    content_type = "text/plain; charset=utf-8"
                else:
                    body = json.dumps(payload).encode("utf-8")
                    content_type = "application/json"
                self.send_response(status)
                self.send_header("Content-Type", content_type)
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Connection", "close")
                for key, value in (headers or {}).items():
                    self.send_header(key, value)
                self.end_headers()
                try:
                    self.wfile.write(body)
                except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                    pass

            def do_GET(self) -> None:  # noqa: N802
                path = urlsplit(self.path).path
                if path in ("/v1/models", "/models"):
                    self._send_json(200, {
                        "object": "list",
                        "data": [{"id": name, "object": "model"} for name in owner.models],
                    })
                elif path in ("/api/v0/models",):
                    self._send_json(200, {
                        "object": "list",
                        "data": [{
                            "id": name,
                            "object": "model",
                            "loaded_context_length": owner.loaded_context,
                        } for name in owner.models],
                    })
                else:
                    self._send_json(404, {"error": {"message": f"unknown path {path}"}})

            def do_POST(self) -> None:  # noqa: N802
                path = urlsplit(self.path).path
                length = int(self.headers.get("Content-Length") or 0)
                raw = self.rfile.read(length) if length else b"{}"
                try:
                    payload = json.loads(raw.decode("utf-8") or "{}")
                except (UnicodeDecodeError, json.JSONDecodeError):
                    self._send_json(400, "invalid JSON request body")
                    return
                if path in ("/v1/embeddings", "/embeddings"):
                    self._handle_embeddings(payload)
                elif path in ("/v1/chat/completions", "/chat/completions"):
                    self._handle_chat(payload)
                else:
                    self._send_json(404, {"error": {"message": f"unknown path {path}"}})

            def _handle_embeddings(self, payload: dict[str, Any]) -> None:
                with owner._lock:
                    owner.embedding_requests.append(payload)
                    fault = owner.embedding_faults.pop(0) if owner.embedding_faults else None
                reply = _normalize_reply(fault) if fault is not None else None
                if reply is not None:
                    if reply.delay:
                        time.sleep(reply.delay)
                    if reply.status != 200:
                        self._send_json(reply.status, reply.body or "embedding fault",
                                        reply.headers)
                        return
                texts = payload.get("input", [])
                if isinstance(texts, str):
                    texts = [texts]
                data = [{
                    "object": "embedding",
                    "index": index,
                    "embedding": deterministic_embedding(str(text), owner.embedding_dim),
                } for index, text in enumerate(texts)]
                tokens = sum(len(_TOKEN.findall(str(text))) for text in texts) or len(texts)
                self._send_json(200, {
                    "object": "list",
                    "model": payload.get("model", "fake-embedder"),
                    "data": data,
                    "usage": {"prompt_tokens": tokens, "total_tokens": tokens},
                })

            def _handle_chat(self, payload: dict[str, Any]) -> None:
                with owner._lock:
                    owner.requests.append({
                        "path": self.path,
                        "payload": payload,
                        "headers": {key.lower(): value for key, value in self.headers.items()},
                    })
                    route = owner._resolve_route(payload)
                    count = owner._counts.get(route or "", 0)
                    if route is not None:
                        owner._counts[route] = count + 1
                    try:
                        spec = owner._next_spec(route, payload, count)
                    except Exception as exc:  # noqa: BLE001 - script bug -> fast 500
                        self._send_json(500, f"fake handler error: {exc}")
                        return
                if spec is None:
                    self._send_json(
                        400,
                        f"fake model server has no script for route {route!r} "
                        f"(model={payload.get('model')!r})",
                    )
                    return
                try:
                    reply = _normalize_reply(spec)
                except Exception as exc:  # noqa: BLE001 - report script bug to test
                    self._send_json(500, f"bad fake reply: {exc}")
                    return
                if reply.delay:
                    time.sleep(reply.delay)
                if reply.status != 200:
                    self._send_json(reply.status, reply.body or "fake error", reply.headers)
                    return
                if reply.body is not None:
                    self._send_json(reply.status, reply.body, reply.headers)
                    return
                messages = payload.get("messages") or []
                prompt_text = "\n".join(str(item.get("content", "")) for item in messages)
                usage = reply.usage or {
                    "prompt_tokens": max(1, len(prompt_text) // 4),
                    "completion_tokens": max(0, len(reply.content) // 4),
                }
                self._send_json(reply.status, {
                    "id": "chatcmpl-fake",
                    "object": "chat.completion",
                    "model": payload.get("model", "fake"),
                    "choices": [{
                        "index": 0,
                        "message": {"role": "assistant", "content": reply.content},
                        "finish_reason": reply.finish_reason,
                    }],
                    "usage": usage,
                }, reply.headers)

        self._httpd = _HTTPServer((self.host, 0), Handler)
        self._httpd.owner = self  # type: ignore[attr-defined]
        port = self._httpd.server_address[1]
        self._base_url = f"http://{self.host}:{port}/v1"
        self._thread = threading.Thread(
            target=lambda: self._httpd.serve_forever(poll_interval=0.02),
            name="fake-model-server",
            daemon=True,
        )
        self._thread.start()
        return self

    def close(self) -> None:
        if self._httpd is not None:
            self._httpd.shutdown()
            self._httpd.server_close()
            self._httpd = None
        if self._thread is not None:
            self._thread.join(timeout=5)
            self._thread = None
        self._base_url = ""

    def __enter__(self) -> FakeModelServer:
        return self.start()

    def __exit__(self, *exc: Any) -> None:
        self.close()

    # ---------------- routing ----------------
    def _route_keys(self) -> list[str]:
        return list(dict.fromkeys([*self._scripts.keys(), *self._handlers.keys()]))

    def _resolve_route(self, payload: dict[str, Any]) -> str | None:
        schema = (
            ((payload.get("response_format") or {}).get("json_schema") or {}).get("name")
        )
        model = payload.get("model")
        keys = self._route_keys()
        if schema and schema in keys:
            return schema
        if model and model in keys:
            return model
        messages = payload.get("messages") or []
        text = "\n".join(str(item.get("content", "")) for item in messages)
        for key in keys:
            if key and key not in (schema, model) and key in text:
                return key
        return None

    def _next_spec(
        self, route: str | None, payload: dict[str, Any], count: int
    ) -> Any:
        if route is None:
            return None
        queue = self._scripts.get(route)
        if queue:
            return queue.pop(0)
        handler = self._handlers.get(route)
        if handler is not None:
            return handler(payload, count)
        return None


__all__ = ["FakeModelServer", "Reply", "deterministic_embedding"]
