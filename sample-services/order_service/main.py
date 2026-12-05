"""Simulated Order Service depending on payment-service (hard) and notification-service (soft)."""

from __future__ import annotations

import asyncio
import os
import uuid

import httpx
from fastapi import FastAPI
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from common.observability import attach_observability, current_trace_id, inject_trace_headers

SERVICE_NAME = "order-service"


class OrderRequest(BaseModel):
    customer_email: str = Field(min_length=3, max_length=320)
    amount: float = Field(gt=0)
    item: str = Field(default="cloud-plan", min_length=1, max_length=100)


def create_app(
    *,
    payment_url: str | None = None,
    notification_url: str | None = None,
    payment_transport: httpx.AsyncBaseTransport | None = None,
    notification_transport: httpx.AsyncBaseTransport | None = None,
    timeout_seconds: float | None = None,
) -> FastAPI:
    app = FastAPI(title="NexusOps Sample — Order Service", version="0.1.0")
    _, logger = attach_observability(app, SERVICE_NAME)

    pay_base = (payment_url or os.getenv("PAYMENT_SERVICE_URL", "http://localhost:8001")).rstrip(
        "/"
    )
    notif_base = (
        notification_url or os.getenv("NOTIFICATION_SERVICE_URL", "http://localhost:8003")
    ).rstrip("/")
    timeout = timeout_seconds or float(os.getenv("UPSTREAM_TIMEOUT_SECONDS", "1.5"))

    @app.get("/health")
    async def health() -> dict[str, str]:
        return {"status": "healthy", "service": SERVICE_NAME}

    @app.post("/orders")
    async def create_order(body: OrderRequest) -> JSONResponse:
        order_id = f"ord_{uuid.uuid4().hex[:12]}"
        headers = inject_trace_headers()

        # Hard dependency: order cannot be confirmed without capturing payment.
        # asyncio.wait_for enforces a true total wall-clock deadline (works over HTTP and ASGI).
        try:
            async with httpx.AsyncClient(
                base_url=pay_base, transport=payment_transport, timeout=timeout
            ) as client:
                pay_resp = await asyncio.wait_for(
                    client.post(
                        "/payments",
                        json={"order_id": order_id, "amount": body.amount, "currency": "USD"},
                        headers=headers,
                    ),
                    timeout=timeout,
                )
        except (httpx.TimeoutException, TimeoutError):
            logger.error(
                "upstream payment-service timed out",
                extra={"extra_fields": {"order_id": order_id, "timeout_s": timeout}},
            )
            return JSONResponse(
                status_code=504,
                content={
                    "error": "payment_timeout",
                    "message": "Upstream payment-service timed out",
                    "order_id": order_id,
                    "trace_id": current_trace_id(),
                },
            )
        except httpx.HTTPError as exc:
            logger.error(
                "upstream payment-service unreachable: %s",
                exc,
                extra={"extra_fields": {"order_id": order_id}},
            )
            return JSONResponse(
                status_code=502,
                content={
                    "error": "payment_unreachable",
                    "message": "Upstream payment-service unreachable",
                    "order_id": order_id,
                    "trace_id": current_trace_id(),
                },
            )

        if pay_resp.status_code >= 500:
            logger.error(
                "upstream payment-service returned HTTP %d",
                pay_resp.status_code,
                extra={
                    "extra_fields": {
                        "order_id": order_id,
                        "upstream_status": pay_resp.status_code,
                    }
                },
            )
            return JSONResponse(
                status_code=502,
                content={
                    "error": "payment_failed",
                    "message": f"Upstream payment-service failed ({pay_resp.status_code})",
                    "order_id": order_id,
                    "upstream_status": pay_resp.status_code,
                    "trace_id": current_trace_id(),
                },
            )

        payment_data = pay_resp.json()

        # Soft dependency: notify customer, degrade gracefully if notification-service fails.
        notification_status = "sent"
        try:
            async with httpx.AsyncClient(
                base_url=notif_base, transport=notification_transport, timeout=timeout
            ) as client:
                notif_resp = await client.post(
                    "/notifications",
                    json={
                        "order_id": order_id,
                        "recipient": body.customer_email,
                        "message": f"Order {order_id} confirmed for {body.item}",
                    },
                    headers=headers,
                )
                if notif_resp.status_code >= 500:
                    notification_status = "failed"
                    logger.warning(
                        "downstream notification-service returned HTTP %d",
                        notif_resp.status_code,
                        extra={"extra_fields": {"order_id": order_id}},
                    )
        except httpx.HTTPError as exc:
            notification_status = "failed"
            logger.warning(
                "downstream notification-service failed: %s",
                exc,
                extra={"extra_fields": {"order_id": order_id}},
            )

        return JSONResponse(
            status_code=201,
            content={
                "order_id": order_id,
                "payment_id": payment_data["payment_id"],
                "status": "confirmed",
                "notification_status": notification_status,
                "trace_id": current_trace_id(),
            },
        )

    return app


app = create_app()
