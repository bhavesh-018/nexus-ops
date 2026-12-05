"""Simulated Payment Service with DB connection-pool model and chaos endpoints."""

from __future__ import annotations

import asyncio
import logging
import random
import uuid
from dataclasses import dataclass

from fastapi import FastAPI
from fastapi.responses import JSONResponse
from prometheus_client import Gauge
from pydantic import BaseModel, Field

from common.observability import attach_observability, current_trace_id

SERVICE_NAME = "payment-service"


@dataclass
class ChaosState:
    db_exhaustion: bool = False
    latency_ms: int = 0
    http_500_rate: float = 0.0


class PaymentRequest(BaseModel):
    order_id: str = Field(min_length=1, max_length=100)
    amount: float = Field(gt=0)
    currency: str = Field(default="USD", min_length=3, max_length=3)


class DbExhaustionToggle(BaseModel):
    enabled: bool = True


class LatencySpikeToggle(BaseModel):
    latency_ms: int = Field(default=1500, ge=0, le=30_000)


class Http500Toggle(BaseModel):
    rate: float = Field(default=1.0, ge=0.0, le=1.0)


def create_app(max_db_connections: int = 20) -> FastAPI:
    app = FastAPI(title="NexusOps Sample — Payment Service", version="0.1.0")
    metrics, logger = attach_observability(app, SERVICE_NAME)
    chaos = ChaosState()

    db_pool_active = Gauge(
        "db_pool_active_connections",
        "Active connections in the simulated database pool",
        labelnames=("service",),
        registry=metrics.registry,
    )
    db_pool_max = Gauge(
        "db_pool_max_connections",
        "Maximum connections in the simulated database pool",
        labelnames=("service",),
        registry=metrics.registry,
    )
    chaos_fault_active = Gauge(
        "chaos_fault_active",
        "Whether a specific chaos fault is enabled (1) or disabled (0)",
        labelnames=("service", "fault"),
        registry=metrics.registry,
    )

    def sync_gauges() -> None:
        db_pool_max.labels(service=SERVICE_NAME).set(max_db_connections)
        db_pool_active.labels(service=SERVICE_NAME).set(
            max_db_connections if chaos.db_exhaustion else 2
        )
        chaos_fault_active.labels(service=SERVICE_NAME, fault="db_exhaustion").set(
            1 if chaos.db_exhaustion else 0
        )
        chaos_fault_active.labels(service=SERVICE_NAME, fault="latency_spike").set(
            1 if chaos.latency_ms > 0 else 0
        )
        chaos_fault_active.labels(service=SERVICE_NAME, fault="http_500").set(
            1 if chaos.http_500_rate > 0 else 0
        )
        metrics.service_up.labels(service=SERVICE_NAME).set(0 if chaos.db_exhaustion else 1)

    sync_gauges()

    @app.get("/health")
    async def health() -> JSONResponse:
        if chaos.db_exhaustion:
            return JSONResponse(
                status_code=503,
                content={
                    "status": "degraded",
                    "service": SERVICE_NAME,
                    "reason": "database connection pool exhausted",
                    "db_pool": {"active": max_db_connections, "max": max_db_connections},
                },
            )
        return JSONResponse(
            status_code=200,
            content={
                "status": "healthy",
                "service": SERVICE_NAME,
                "db_pool": {"active": 2, "max": max_db_connections},
            },
        )

    @app.post("/payments")
    async def charge_payment(body: PaymentRequest) -> JSONResponse:
        if chaos.latency_ms > 0:
            logger.warning(
                "injected payment latency spike",
                extra={"extra_fields": {"order_id": body.order_id, "latency_ms": chaos.latency_ms}},
            )
            await asyncio.sleep(chaos.latency_ms / 1000.0)

        if chaos.db_exhaustion:
            logger.error(
                "database connection pool exhausted: %d/%d connections active",
                max_db_connections,
                max_db_connections,
                extra={"extra_fields": {"order_id": body.order_id, "fault": "db_exhaustion"}},
            )
            return JSONResponse(
                status_code=503,
                content={
                    "error": "db_pool_exhausted",
                    "message": "Database connection pool exhausted",
                    "trace_id": current_trace_id(),
                },
            )

        if chaos.http_500_rate > 0 and random.random() < chaos.http_500_rate:
            logger.error(
                "simulated payment gateway internal server error",
                extra={"extra_fields": {"order_id": body.order_id, "fault": "http_500"}},
            )
            return JSONResponse(
                status_code=500,
                content={
                    "error": "payment_gateway_error",
                    "message": "Simulated HTTP 500 error in payment-service",
                    "trace_id": current_trace_id(),
                },
            )

        payment_id = f"pay_{uuid.uuid4().hex[:12]}"
        logger.log(
            logging.INFO,
            "payment captured",
            extra={
                "extra_fields": {
                    "payment_id": payment_id,
                    "order_id": body.order_id,
                    "amount": body.amount,
                    "currency": body.currency,
                }
            },
        )
        return JSONResponse(
            status_code=200,
            content={
                "payment_id": payment_id,
                "order_id": body.order_id,
                "status": "captured",
                "trace_id": current_trace_id(),
            },
        )

    @app.get("/chaos")
    async def get_chaos() -> dict[str, object]:
        return {
            "service": SERVICE_NAME,
            "db_exhaustion": chaos.db_exhaustion,
            "latency_ms": chaos.latency_ms,
            "http_500_rate": chaos.http_500_rate,
        }

    @app.post("/chaos/db-exhaustion")
    async def toggle_db_exhaustion(body: DbExhaustionToggle) -> dict[str, object]:
        chaos.db_exhaustion = body.enabled
        sync_gauges()
        logger.warning(
            "chaos toggle updated",
            extra={"extra_fields": {"fault": "db_exhaustion", "enabled": body.enabled}},
        )
        return await get_chaos()

    @app.post("/chaos/latency-spike")
    async def toggle_latency_spike(body: LatencySpikeToggle) -> dict[str, object]:
        chaos.latency_ms = body.latency_ms
        sync_gauges()
        logger.warning(
            "chaos toggle updated",
            extra={"extra_fields": {"fault": "latency_spike", "latency_ms": body.latency_ms}},
        )
        return await get_chaos()

    @app.post("/chaos/http-500")
    async def toggle_http_500(body: Http500Toggle) -> dict[str, object]:
        chaos.http_500_rate = body.rate
        sync_gauges()
        logger.warning(
            "chaos toggle updated",
            extra={"extra_fields": {"fault": "http_500", "rate": body.rate}},
        )
        return await get_chaos()

    @app.post("/chaos/reset")
    async def reset_chaos() -> dict[str, object]:
        chaos.db_exhaustion = False
        chaos.latency_ms = 0
        chaos.http_500_rate = 0.0
        sync_gauges()
        logger.info("chaos toggles reset to healthy defaults")
        return await get_chaos()

    return app


app = create_app()
