"""Integration tests for /api/v1/telemetry (ingest, query, trace correlation, RBAC, tenancy)."""

import os
from datetime import UTC, datetime, timedelta

import httpx
import pytest

from tests.helpers import add_user, create_service, register_org

pytestmark = pytest.mark.skipif(
    os.getenv("RUN_INTEGRATION") != "1", reason="set RUN_INTEGRATION=1 to run"
)


async def test_ingest_query_and_correlate_trace_across_services(
    client: httpx.AsyncClient,
) -> None:
    admin = await register_org(client)
    operator = await add_user(client, admin, "operator")
    order_svc = await create_service(client, admin, "Order Service")
    pay_svc = await create_service(client, admin, "Payment Service")

    t0 = datetime.now(UTC) - timedelta(seconds=5)
    t1 = t0 + timedelta(seconds=1)
    trace_id = "2837779c91a3fa097b722898efa31268"

    ingest = await client.post(
        "/api/v1/telemetry/events",
        headers=operator.headers,
        json={
            "events": [
                {
                    "service_id": order_svc["id"],
                    "event_type": "log",
                    "severity": "info",
                    "trace_id": trace_id,
                    "message": "order received, calling payment-service",
                    "occurred_at": t0.isoformat(),
                },
                {
                    "service_id": pay_svc["id"],
                    "event_type": "log",
                    "severity": "error",
                    "trace_id": trace_id,
                    "message": "database connection pool exhausted",
                    "attributes": {"fault": "db_exhaustion"},
                    "occurred_at": t1.isoformat(),
                },
            ]
        },
    )
    assert ingest.status_code == 201, ingest.text
    assert len(ingest.json()) == 2

    # Filter by severity and substring search.
    errors = await client.get(
        "/api/v1/telemetry/events?severity=error&search=pool+exhausted",
        headers=admin.headers,
    )
    assert errors.status_code == 200
    assert len(errors.json()) == 1
    assert errors.json()[0]["service_id"] == pay_svc["id"]

    # Cross-service trace timeline must return events in chronological order.
    timeline = await client.get(f"/api/v1/telemetry/traces/{trace_id}", headers=admin.headers)
    assert timeline.status_code == 200
    body = timeline.json()
    assert body["event_count"] == 2
    assert body["services_involved"] == [order_svc["id"], pay_svc["id"]]
    assert body["events"][0]["service_id"] == order_svc["id"]
    assert body["events"][1]["service_id"] == pay_svc["id"]

    missing = await client.get("/api/v1/telemetry/traces/nonexistent", headers=admin.headers)
    assert missing.status_code == 404


async def test_ingest_query_and_summarize_metrics(client: httpx.AsyncClient) -> None:
    admin = await register_org(client)
    pay_svc = await create_service(client, admin, "Payment Service")

    base = datetime.now(UTC) - timedelta(minutes=2)
    resp = await client.post(
        "/api/v1/telemetry/metrics",
        headers=admin.headers,
        json={
            "metrics": [
                {
                    "service_id": pay_svc["id"],
                    "name": "latency_p95_ms",
                    "value": 120.0,
                    "recorded_at": base.isoformat(),
                },
                {
                    "service_id": pay_svc["id"],
                    "name": "latency_p95_ms",
                    "value": 240.0,
                    "recorded_at": (base + timedelta(seconds=30)).isoformat(),
                },
                {
                    "service_id": pay_svc["id"],
                    "name": "latency_p95_ms",
                    "value": 180.0,
                    "recorded_at": (base + timedelta(seconds=60)).isoformat(),
                },
                {
                    "service_id": pay_svc["id"],
                    "name": "error_rate_percent",
                    "value": 12.5,
                    "recorded_at": (base + timedelta(seconds=60)).isoformat(),
                },
            ]
        },
    )
    assert resp.status_code == 201, resp.text

    series = await client.get(
        f"/api/v1/telemetry/metrics?service_id={pay_svc['id']}&name=latency_p95_ms",
        headers=admin.headers,
    )
    assert series.status_code == 200
    assert [pt["value"] for pt in series.json()] == [180.0, 240.0, 120.0]

    summary = await client.get(
        f"/api/v1/telemetry/metrics/summary?service_id={pay_svc['id']}",
        headers=admin.headers,
    )
    assert summary.status_code == 200
    by_name = {item["name"]: item for item in summary.json()}
    assert by_name["latency_p95_ms"]["count"] == 3
    assert by_name["latency_p95_ms"]["min"] == 120.0
    assert by_name["latency_p95_ms"]["max"] == 240.0
    assert by_name["latency_p95_ms"]["avg"] == 180.0
    assert by_name["latency_p95_ms"]["latest"] == 180.0
    assert by_name["error_rate_percent"]["latest"] == 12.5


async def test_telemetry_rbac_and_tenant_isolation(client: httpx.AsyncClient) -> None:
    org_a = await register_org(client, "Org A")
    viewer_a = await add_user(client, org_a, "viewer")
    org_b = await register_org(client, "Org B")
    svc_a = await create_service(client, org_a, "Secret Payment")

    # Viewer cannot ingest telemetry, but can query.
    event_payload = {"events": [{"service_id": svc_a["id"], "message": "hello"}]}
    metric_payload = {"metrics": [{"service_id": svc_a["id"], "name": "cpu_percent", "value": 10}]}
    assert (
        await client.post("/api/v1/telemetry/events", headers=viewer_a.headers, json=event_payload)
    ).status_code == 403
    assert (
        await client.post(
            "/api/v1/telemetry/metrics", headers=viewer_a.headers, json=metric_payload
        )
    ).status_code == 403
    viewer_read = await client.get("/api/v1/telemetry/events", headers=viewer_a.headers)
    assert viewer_read.status_code == 200

    # Org A ingests an event with a trace_id.
    trace_id = "aaaa1111bbbb2222cccc3333dddd4444"
    traced = {"events": [{"service_id": svc_a["id"], "trace_id": trace_id, "message": "secret"}]}
    assert (
        await client.post("/api/v1/telemetry/events", headers=org_a.headers, json=traced)
    ).status_code == 201

    # Org B cannot ingest into Org A's service, nor read Org A's events/metrics/traces.
    assert (
        await client.post("/api/v1/telemetry/events", headers=org_b.headers, json=event_payload)
    ).status_code == 404
    assert (
        await client.post("/api/v1/telemetry/metrics", headers=org_b.headers, json=metric_payload)
    ).status_code == 404
    assert (await client.get("/api/v1/telemetry/events", headers=org_b.headers)).json() == []
    assert (await client.get("/api/v1/telemetry/metrics", headers=org_b.headers)).json() == []
    assert (
        await client.get(f"/api/v1/telemetry/traces/{trace_id}", headers=org_b.headers)
    ).status_code == 404
    assert (
        await client.get(
            f"/api/v1/telemetry/metrics/summary?service_id={svc_a['id']}", headers=org_b.headers
        )
    ).status_code == 404
