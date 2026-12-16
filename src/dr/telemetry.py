"""Optional OpenTelemetry export plus a dependency-free local trace context."""

from __future__ import annotations

import os
from collections.abc import Generator
from contextlib import contextmanager
from importlib import import_module
from typing import Any

_trace: Any | None = None
_configured = False
_api_trace: Any | None
try:
    from opentelemetry import trace as _api_trace
except ImportError:
    _api_trace = None


def configure() -> None:
    """Enable OTLP export only when the user explicitly configures an endpoint."""
    global _trace, _configured
    if _configured:
        return
    _configured = True
    if not os.environ.get("OTEL_EXPORTER_OTLP_ENDPOINT"):
        _trace = _api_trace
        _configured = True
        return
    try:
        trace = import_module("opentelemetry.trace")
        exporter = import_module(
            "opentelemetry.exporter.otlp.proto.http.trace_exporter"
        ).OTLPSpanExporter
        resource = import_module("opentelemetry.sdk.resources").Resource
        provider_type = import_module("opentelemetry.sdk.trace").TracerProvider
        processor = import_module("opentelemetry.sdk.trace.export").BatchSpanProcessor
    except ImportError as exc:
        raise RuntimeError(
            "OTLP endpoint is configured but telemetry dependencies are missing; "
            "install the 'telemetry' extra"
        ) from exc
    provider = provider_type(resource=resource.create({"service.name": "deepresearch"}))
    provider.add_span_processor(processor(exporter()))
    trace.set_tracer_provider(provider)
    _trace = trace
    _configured = True


@contextmanager
def span(name: str, attributes: dict[str, Any] | None = None) -> Generator[Any, None, None]:
    if _trace is None:
        yield None
        return
    tracer = _trace.get_tracer("deepresearch")
    with tracer.start_as_current_span(name, attributes=attributes or {}) as current:
        try:
            yield current
        except Exception as exc:
            current.record_exception(exc)
            status_type = import_module("opentelemetry.trace").Status
            status_code = import_module("opentelemetry.trace").StatusCode

            current.set_status(status_type(status_code.ERROR, str(exc)))
            raise

