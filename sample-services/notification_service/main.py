"""Simulated Notification Service receiving order confirmations."""

from __future__ import annotations

import uuid
from dataclasses import dataclass

from fastapi import FastAPI
from fastapi.responses import JSONResponse
from prometheus_client import Counter
from pydantic import BaseModel, Field

from common.observability import attach_observability, current_trace_id

SERVICE_NAME = "notification-service"


@dataclass
class NotificationChaos:
    fail_all: bool = False


class NotificationRequest(BaseModel):
    order_id: str = Field(min_length=1, max_length=100)
    recipient: str = Field(min_length=3, max_length=320)
    message: str = Field(min_length=1, max_length=500)


class FailureToggle(BaseModel):
    enabled: bool = True


def create_app() -> FastAPI:
    app = FastAPI(title="NexusOps Sample — Notification Service", version="0.1.0")
    metrics, logger = attach_observability(app, SERVICE_NAME)
    chaos = NotificationChaos()

    notifications_total = Counter(
        "notifications_sent_total",
        "Total notifications attempted by status",
        labelnames=("service", "status"),
        registry=metrics.registry,
    )

    @app.get("/health")
    async def health() -> JSONResponse:
        if chaos.fail_all:
            return JSONResponse(
                status_code=503,
                content={"status": "degraded", "service": SERVICE_NAME, "reason": "fault injected"},
            )
        return JSONResponse(
            status_code=200,
            content={"status": "healthy", "service": SERVICE_NAME},
        )

    @app.post("/notifications")
    async def send_notification(body: NotificationRequest) -> JSONResponse:
        if chaos.fail_all:
            notifications_total.labels(service=SERVICE_NAME, status="failed").inc()
            logger.error(
                "notification delivery failed due to injected fault",
                extra={"extra_fields": {"order_id": body.order_id, "recipient": body.recipient}},
            )
            return JSONResponse(
                status_code=500,
                content={
                    "error": "notification_delivery_failed",
                    "message": "Simulated notification delivery failure",
                    "trace_id": current_trace_id(),
                },
            )

        notif_id = f"ntf_{uuid.uuid4().hex[:12]}"
        notifications_total.labels(service=SERVICE_NAME, status="sent").inc()
        logger.info(
            "notification delivered",
            extra={
                "extra_fields": {
                    "notification_id": notif_id,
                    "order_id": body.order_id,
                    "recipient": body.recipient,
                }
            },
        )
        return JSONResponse(
            status_code=202,
            content={
                "notification_id": notif_id,
                "order_id": body.order_id,
                "status": "sent",
                "trace_id": current_trace_id(),
            },
        )

    @app.post("/chaos/http-500")
    async def toggle_failure(body: FailureToggle) -> dict[str, object]:
        chaos.fail_all = body.enabled
        metrics.service_up.labels(service=SERVICE_NAME).set(0 if body.enabled else 1)
        return {"service": SERVICE_NAME, "fail_all": chaos.fail_all}

    @app.post("/chaos/reset")
    async def reset_chaos() -> dict[str, object]:
        chaos.fail_all = False
        metrics.service_up.labels(service=SERVICE_NAME).set(1)
        return {"service": SERVICE_NAME, "fail_all": False}

    return app


app = create_app()
