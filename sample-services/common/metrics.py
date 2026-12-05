"""Per-service Prometheus registry and standard HTTP metrics."""

from __future__ import annotations

from dataclasses import dataclass

from fastapi import APIRouter, Response
from prometheus_client import (
    CONTENT_TYPE_LATEST,
    CollectorRegistry,
    Counter,
    Gauge,
    Histogram,
    generate_latest,
)


@dataclass
class ServiceMetrics:
    service_name: str
    registry: CollectorRegistry
    http_requests_total: Counter
    http_request_duration_seconds: Histogram
    service_up: Gauge


def create_service_metrics(service_name: str) -> ServiceMetrics:
    """Create an isolated Prometheus registry so multiple apps can coexist in tests."""
    registry = CollectorRegistry()
    requests = Counter(
        "http_requests_total",
        "Total HTTP requests handled by the service",
        labelnames=("service", "method", "path", "status_code"),
        registry=registry,
    )
    duration = Histogram(
        "http_request_duration_seconds",
        "HTTP request latency in seconds",
        labelnames=("service", "method", "path"),
        buckets=(0.01, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0),
        registry=registry,
    )
    up = Gauge(
        "service_up",
        "Whether the service is currently healthy (1) or degraded/down (0)",
        labelnames=("service",),
        registry=registry,
    )
    up.labels(service=service_name).set(1)
    return ServiceMetrics(
        service_name=service_name,
        registry=registry,
        http_requests_total=requests,
        http_request_duration_seconds=duration,
        service_up=up,
    )


def create_metrics_router(metrics: ServiceMetrics) -> APIRouter:
    router = APIRouter(tags=["observability"])

    @router.get("/metrics")
    async def prometheus_metrics() -> Response:
        return Response(
            content=generate_latest(metrics.registry),
            media_type=CONTENT_TYPE_LATEST,
        )

    return router
