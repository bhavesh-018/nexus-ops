"""Structured JSON logging and OpenTelemetry tracing shared by sample microservices."""

from __future__ import annotations

import json
import logging
import os
import time
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from typing import Any

from fastapi import FastAPI, Request, Response
from opentelemetry import propagate, trace
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor
from opentelemetry.trace import SpanKind, StatusCode, Tracer

from common.metrics import ServiceMetrics, create_metrics_router, create_service_metrics


class TraceJsonFormatter(logging.Formatter):
    """Structured JSON logs with active OpenTelemetry trace_id and span_id."""

    def __init__(self, service_name: str) -> None:
        super().__init__()
        self._service_name = service_name

    def format(self, record: logging.LogRecord) -> str:
        span = trace.get_current_span()
        ctx = span.get_span_context() if span is not None else None
        trace_id = f"{ctx.trace_id:032x}" if ctx and ctx.is_valid else None
        span_id = f"{ctx.span_id:016x}" if ctx and ctx.is_valid else None

        payload: dict[str, Any] = {
            "ts": datetime.fromtimestamp(record.created, UTC).isoformat(),
            "level": record.levelname,
            "service": self._service_name,
            "logger": record.name,
            "message": record.getMessage(),
            "trace_id": trace_id,
            "span_id": span_id,
        }
        extra_fields = getattr(record, "extra_fields", None)
        if isinstance(extra_fields, dict):
            payload.update(extra_fields)
        if record.exc_info:
            payload["exception"] = self.formatException(record.exc_info)
        return json.dumps(payload)


def get_service_logger(service_name: str) -> logging.Logger:
    logger = logging.getLogger(f"nexusops.sample.{service_name}")
    if not logger.handlers:
        handler = logging.StreamHandler()
        handler.setFormatter(TraceJsonFormatter(service_name))
        logger.addHandler(handler)
        logger.propagate = False
    logger.setLevel(os.getenv("LOG_LEVEL", "INFO").upper())
    return logger


def create_tracer(service_name: str) -> Tracer:
    """Create a per-service TracerProvider; exports OTLP when OTEL_EXPORTER_OTLP_ENDPOINT is set."""
    resource = Resource.create({"service.name": service_name})
    provider = TracerProvider(resource=resource)
    otlp_endpoint = os.getenv("OTEL_EXPORTER_OTLP_ENDPOINT", "").strip()
    if otlp_endpoint:
        endpoint = otlp_endpoint.rstrip("/")
        if not endpoint.endswith("/v1/traces"):
            endpoint = f"{endpoint}/v1/traces"
        provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter(endpoint=endpoint)))
    return provider.get_tracer(service_name)


def inject_trace_headers(headers: dict[str, str] | None = None) -> dict[str, str]:
    """Attach W3C traceparent/tracestate headers from the active span to outgoing calls."""
    carrier = dict(headers) if headers else {}
    propagate.inject(carrier)
    return carrier


def current_trace_id() -> str | None:
    span = trace.get_current_span()
    ctx = span.get_span_context() if span is not None else None
    return f"{ctx.trace_id:032x}" if ctx and ctx.is_valid else None


def attach_observability(app: FastAPI, service_name: str) -> tuple[ServiceMetrics, logging.Logger]:
    """Wire tracing middleware, structured request logs, and /metrics onto a FastAPI app."""
    metrics = create_service_metrics(service_name)
    logger = get_service_logger(service_name)
    tracer = create_tracer(service_name)
    app.include_router(create_metrics_router(metrics))

    @app.middleware("http")
    async def observability_middleware(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        start = time.perf_counter()
        parent_ctx = propagate.extract(dict(request.headers))
        path = request.url.path
        method = request.method

        with tracer.start_as_current_span(
            f"{method} {path}",
            context=parent_ctx,
            kind=SpanKind.SERVER,
            attributes={"http.method": method, "http.target": path, "service.name": service_name},
        ) as span:
            status_code = 500
            try:
                response = await call_next(request)
                status_code = response.status_code
                span.set_attribute("http.status_code", status_code)
                if status_code >= 500:
                    span.set_status(StatusCode.ERROR)
                tid = current_trace_id()
                if tid:
                    response.headers["X-Trace-Id"] = tid
                return response
            except Exception as exc:
                span.record_exception(exc)
                span.set_status(StatusCode.ERROR, str(exc))
                raise
            finally:
                duration = time.perf_counter() - start
                if path != "/metrics":
                    metrics.http_requests_total.labels(
                        service=service_name,
                        method=method,
                        path=path,
                        status_code=str(status_code),
                    ).inc()
                    metrics.http_request_duration_seconds.labels(
                        service=service_name,
                        method=method,
                        path=path,
                    ).observe(duration)
                    level = logging.ERROR if status_code >= 500 else logging.INFO
                    logger.log(
                        level,
                        "request completed",
                        extra={
                            "extra_fields": {
                                "method": method,
                                "path": path,
                                "status_code": status_code,
                                "duration_ms": round(duration * 1000, 2),
                            }
                        },
                    )

    return metrics, logger
