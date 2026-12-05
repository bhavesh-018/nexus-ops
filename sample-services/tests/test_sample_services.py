"""Tests for sample microservices: happy path, trace propagation, chaos cascades, metrics."""

from __future__ import annotations

import json
import logging

import httpx
from opentelemetry.trace import TraceFlags

from common.observability import TraceJsonFormatter
from notification_service.main import create_app as create_notification_app
from order_service.main import create_app as create_order_app
from payment_service.main import create_app as create_payment_app


def build_cluster(timeout_seconds: float = 1.5):
    payment_app = create_payment_app(max_db_connections=20)
    notification_app = create_notification_app()
    order_app = create_order_app(
        payment_url="http://payment.local",
        notification_url="http://notification.local",
        payment_transport=httpx.ASGITransport(app=payment_app),
        notification_transport=httpx.ASGITransport(app=notification_app),
        timeout_seconds=timeout_seconds,
    )
    return payment_app, order_app, notification_app


async def test_healthy_order_flow_propagates_trace_id() -> None:
    payment_app, order_app, notification_app = build_cluster()
    incoming_trace_id = "0123456789abcdef0123456789abcdef"
    traceparent = f"00-{incoming_trace_id}-1111222233334444-{TraceFlags.SAMPLED:02x}"

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=order_app), base_url="http://order.local"
    ) as order_client:
        resp = await order_client.post(
            "/orders",
            json={"customer_email": "ada@acme.io", "amount": 99.5, "item": "cloud-plan"},
            headers={"traceparent": traceparent},
        )

    assert resp.status_code == 201
    body = resp.json()
    assert body["status"] == "confirmed"
    assert body["notification_status"] == "sent"
    assert body["trace_id"] == incoming_trace_id
    assert resp.headers["X-Trace-Id"] == incoming_trace_id

    # Verify Prometheus /metrics recorded traffic on all three services.
    notif_metric = 'notifications_sent_total{service="notification-service",status="sent"}'
    for app, expected_metric in (
        (payment_app, 'http_requests_total{method="POST",path="/payments"'),
        (order_app, 'http_requests_total{method="POST",path="/orders"'),
        (notification_app, notif_metric),
    ):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://svc.local"
        ) as client:
            metrics = await client.get("/metrics")
        assert metrics.status_code == 200
        assert expected_metric in metrics.text


async def test_db_exhaustion_degrades_payment_and_cascades_to_order() -> None:
    payment_app, order_app, _ = build_cluster()
    pay_transport = httpx.ASGITransport(app=payment_app)
    ord_transport = httpx.ASGITransport(app=order_app)

    async with httpx.AsyncClient(transport=pay_transport, base_url="http://payment.local") as pay:
        assert (await pay.get("/health")).status_code == 200
        toggle = await pay.post("/chaos/db-exhaustion", json={"enabled": True})
        assert toggle.status_code == 200
        assert toggle.json()["db_exhaustion"] is True

        degraded_health = await pay.get("/health")
        assert degraded_health.status_code == 503
        assert degraded_health.json()["status"] == "degraded"

        metrics = await pay.get("/metrics")
        assert 'db_pool_active_connections{service="payment-service"} 20.0' in metrics.text
        assert 'service_up{service="payment-service"} 0.0' in metrics.text

    async with httpx.AsyncClient(transport=ord_transport, base_url="http://order.local") as order:
        failed = await order.post(
            "/orders", json={"customer_email": "ada@acme.io", "amount": 49.0}
        )
        assert failed.status_code == 502
        assert failed.json()["upstream_status"] == 503

    # Resetting chaos restores health and order processing.
    async with httpx.AsyncClient(transport=pay_transport, base_url="http://payment.local") as pay:
        await pay.post("/chaos/reset")
        assert (await pay.get("/health")).status_code == 200

    async with httpx.AsyncClient(transport=ord_transport, base_url="http://order.local") as order:
        recovered = await order.post(
            "/orders", json={"customer_email": "ada@acme.io", "amount": 49.0}
        )
        assert recovered.status_code == 201


async def test_http_500_chaos_cascades_to_order_as_502() -> None:
    payment_app, order_app, _ = build_cluster()
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=payment_app), base_url="http://payment.local"
    ) as pay:
        await pay.post("/chaos/http-500", json={"rate": 1.0})

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=order_app), base_url="http://order.local"
    ) as order:
        resp = await order.post("/orders", json={"customer_email": "ada@acme.io", "amount": 10.0})
    assert resp.status_code == 502
    assert resp.json()["upstream_status"] == 500


async def test_latency_spike_causes_order_504_timeout() -> None:
    payment_app, order_app, _ = build_cluster(timeout_seconds=0.05)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=payment_app), base_url="http://payment.local"
    ) as pay:
        await pay.post("/chaos/latency-spike", json={"latency_ms": 200})

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=order_app), base_url="http://order.local"
    ) as order:
        resp = await order.post("/orders", json={"customer_email": "ada@acme.io", "amount": 10.0})
    assert resp.status_code == 504
    assert resp.json()["error"] == "payment_timeout"


async def test_notification_failure_degrades_gracefully_without_blocking_order() -> None:
    _, order_app, notification_app = build_cluster()
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=notification_app), base_url="http://notification.local"
    ) as notif:
        await notif.post("/chaos/http-500", json={"enabled": True})
        assert (await notif.get("/health")).status_code == 503

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=order_app), base_url="http://order.local"
    ) as order:
        resp = await order.post("/orders", json={"customer_email": "ada@acme.io", "amount": 25.0})
    assert resp.status_code == 201
    assert resp.json()["status"] == "confirmed"
    assert resp.json()["notification_status"] == "failed"


def test_trace_json_formatter_outputs_structured_json() -> None:
    record = logging.LogRecord("sample", logging.ERROR, __file__, 1, "pool full", (), None)
    record.extra_fields = {"fault": "db_exhaustion"}
    parsed = json.loads(TraceJsonFormatter("payment-service").format(record))
    assert parsed["service"] == "payment-service"
    assert parsed["level"] == "ERROR"
    assert parsed["message"] == "pool full"
    assert parsed["fault"] == "db_exhaustion"
