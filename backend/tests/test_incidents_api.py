"""Integration tests for incident lifecycle, threshold deduplication, Redis health cache, RBAC."""

import os

import httpx
import pytest

from tests.helpers import add_user, create_service, register_org

pytestmark = pytest.mark.skipif(
    os.getenv("RUN_INTEGRATION") != "1", reason="set RUN_INTEGRATION=1 to run"
)


async def test_metric_breach_creates_deduplicated_incident_and_updates_health_cache(
    client: httpx.AsyncClient,
) -> None:
    admin = await register_org(client)
    svc = await create_service(client, admin, "Payment Service")
    sid = svc["id"]

    # Configure warning (> 5%) and critical (> 15%) thresholds on error_rate_percent.
    for sev, val in (("warning", 5.0), ("critical", 15.0)):
        r = await client.post(
            f"/api/v1/services/{sid}/monitoring-configs",
            headers=admin.headers,
            json={
                "metric_name": "error_rate_percent",
                "operator": "gt",
                "threshold_value": val,
                "window_seconds": 60,
                "severity": sev,
            },
        )
        assert r.status_code == 201, r.text

    # 1. Healthy metric moves service from unknown -> healthy and warms Redis cache.
    ok_metric = await client.post(
        "/api/v1/telemetry/metrics",
        headers=admin.headers,
        json={"metrics": [{"service_id": sid, "name": "error_rate_percent", "value": 0.5}]},
    )
    assert ok_metric.status_code == 201
    health = await client.get(f"/api/v1/services/{sid}/health", headers=admin.headers)
    assert health.status_code == 200
    assert health.json()["status"] == "healthy"
    assert health.json()["active_incidents"] == 0
    assert health.json()["cache_hit"] is True

    # 2. Warning breach creates ONE open incident and sets service to degraded.
    warn_metric = await client.post(
        "/api/v1/telemetry/metrics",
        headers=admin.headers,
        json={"metrics": [{"service_id": sid, "name": "error_rate_percent", "value": 8.0}]},
    )
    assert warn_metric.status_code == 201
    incidents = (await client.get("/api/v1/incidents", headers=admin.headers)).json()
    assert len(incidents) == 1
    inc_id = incidents[0]["id"]
    assert incidents[0]["severity"] == "warning"
    assert incidents[0]["status"] == "open"

    # 3. Critical breach on the SAME metric deduplicates into the SAME incident & escalates!
    crit_metric = await client.post(
        "/api/v1/telemetry/metrics",
        headers=admin.headers,
        json={"metrics": [{"service_id": sid, "name": "error_rate_percent", "value": 22.0}]},
    )
    assert crit_metric.status_code == 201
    incidents_after = (await client.get("/api/v1/incidents", headers=admin.headers)).json()
    assert len(incidents_after) == 1
    assert incidents_after[0]["id"] == inc_id
    assert incidents_after[0]["severity"] == "critical"

    detail = (await client.get(f"/api/v1/incidents/{inc_id}", headers=admin.headers)).json()
    assert [e["event_type"] for e in detail["events"]] == ["created", "threshold_breached"]

    health_down = (await client.get(f"/api/v1/services/{sid}/health", headers=admin.headers)).json()
    assert health_down["status"] == "down"
    assert health_down["active_incidents"] == 1

    # 4. Resolving the incident sets resolved_at and restores service status to healthy.
    resolved = await client.patch(
        f"/api/v1/incidents/{inc_id}",
        headers=admin.headers,
        json={"status": "resolved", "note": "Increased DB connection pool size"},
    )
    assert resolved.status_code == 200
    assert resolved.json()["status"] == "resolved"
    assert resolved.json()["resolved_at"] is not None

    health_ok = (await client.get(f"/api/v1/services/{sid}/health", headers=admin.headers)).json()
    assert health_ok["status"] == "healthy"
    assert health_ok["active_incidents"] == 0

    # 5. A future breach after resolution opens a brand-new incident (partial unique index).
    recur = await client.post(
        "/api/v1/telemetry/metrics",
        headers=admin.headers,
        json={"metrics": [{"service_id": sid, "name": "error_rate_percent", "value": 9.0}]},
    )
    assert recur.status_code == 201
    all_incidents = (await client.get("/api/v1/incidents", headers=admin.headers)).json()
    assert len(all_incidents) == 2


async def test_manual_incident_lifecycle_notes_assignee_and_audit(
    client: httpx.AsyncClient,
) -> None:
    admin = await register_org(client)
    operator = await add_user(client, admin, "operator")
    op_id = (await client.get("/api/v1/auth/me", headers=operator.headers)).json()["id"]
    svc = await create_service(client, admin, "Order Service")

    created = await client.post(
        "/api/v1/incidents",
        headers=operator.headers,
        json={
            "service_id": svc["id"],
            "title": "Elevated checkout timeouts",
            "severity": "warning",
            "description": "Observed 504 spikes from customer reports",
        },
    )
    assert created.status_code == 201, created.text
    inc_id = created.json()["id"]

    updated = await client.patch(
        f"/api/v1/incidents/{inc_id}",
        headers=operator.headers,
        json={"status": "investigating", "assigned_to": op_id},
    )
    assert updated.status_code == 200
    assert updated.json()["status"] == "investigating"
    assert updated.json()["assigned_to"] == op_id

    note = await client.post(
        f"/api/v1/incidents/{inc_id}/events",
        headers=operator.headers,
        json={"description": "Correlated with payment-service latency spike"},
    )
    assert note.status_code == 201

    detail = (await client.get(f"/api/v1/incidents/{inc_id}", headers=operator.headers)).json()
    assert [e["event_type"] for e in detail["events"]] == [
        "created",
        "assigned",
        "status_changed",
        "note_added",
    ]

    logs = (await client.get("/api/v1/audit-logs?limit=50", headers=admin.headers)).json()
    actions = {entry["action"] for entry in logs}
    assert {"incident.created", "incident.updated", "incident.note_added"} <= actions


async def test_incidents_rbac_and_tenant_isolation(client: httpx.AsyncClient) -> None:
    org_a = await register_org(client, "Org A")
    viewer_a = await add_user(client, org_a, "viewer")
    org_b = await register_org(client, "Org B")
    org_b_user_id = (await client.get("/api/v1/auth/me", headers=org_b.headers)).json()["id"]
    svc_a = await create_service(client, org_a, "Secret Billing")

    # Viewer cannot create incidents, but can read.
    assert (
        await client.post(
            "/api/v1/incidents",
            headers=viewer_a.headers,
            json={"service_id": svc_a["id"], "title": "Viewer attempt"},
        )
    ).status_code == 403

    inc = (
        await client.post(
            "/api/v1/incidents",
            headers=org_a.headers,
            json={"service_id": svc_a["id"], "title": "Billing outage", "severity": "critical"},
        )
    ).json()

    assert (await client.get("/api/v1/incidents", headers=viewer_a.headers)).status_code == 200
    assert (
        await client.patch(
            f"/api/v1/incidents/{inc['id']}",
            headers=viewer_a.headers,
            json={"status": "resolved"},
        )
    ).status_code == 403

    # Cannot assign an incident to a user from another organization.
    cross_assign = await client.patch(
        f"/api/v1/incidents/{inc['id']}",
        headers=org_a.headers,
        json={"assigned_to": org_b_user_id},
    )
    assert cross_assign.status_code == 404

    # Org B cannot see or mutate Org A's incident or service health.
    assert (await client.get("/api/v1/incidents", headers=org_b.headers)).json() == []
    assert (
        await client.get(f"/api/v1/incidents/{inc['id']}", headers=org_b.headers)
    ).status_code == 404
    assert (
        await client.patch(
            f"/api/v1/incidents/{inc['id']}",
            headers=org_b.headers,
            json={"status": "resolved"},
        )
    ).status_code == 404
    assert (
        await client.get(f"/api/v1/services/{svc_a['id']}/health", headers=org_b.headers)
    ).status_code == 404
