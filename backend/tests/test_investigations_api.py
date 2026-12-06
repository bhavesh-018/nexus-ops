"""Integration tests for AI Investigation & Assistant REST endpoints (RBAC + multi-tenancy)."""

from __future__ import annotations

import os
import uuid

import httpx
import pytest

pytestmark = pytest.mark.skipif(
    os.getenv("RUN_INTEGRATION") != "1",
    reason="requires Postgres and Redis (set RUN_INTEGRATION=1)",
)


async def _register_admin(client: httpx.AsyncClient, suffix: str) -> dict[str, str]:
    resp = await client.post(
        "/api/v1/auth/register",
        json={
            "organization_name": f"AI API Org {suffix}",
            "email": f"admin-{suffix}@example.com",
            "password": "StrongPassword123!",
            "full_name": "Ada Admin",
        },
    )
    assert resp.status_code == 201, resp.text
    return {"Authorization": f"Bearer {resp.json()['access_token']}"}


async def _create_viewer_headers(
    client: httpx.AsyncClient, admin_headers: dict[str, str], suffix: str
) -> dict[str, str]:
    email = f"viewer-{suffix}@example.com"
    resp = await client.post(
        "/api/v1/users",
        headers=admin_headers,
        json={
            "email": email,
            "password": "ViewerPassword123!",
            "full_name": "Vera Viewer",
            "role": "viewer",
        },
    )
    assert resp.status_code == 201, resp.text
    login = await client.post(
        "/api/v1/auth/login",
        json={"email": email, "password": "ViewerPassword123!"},
    )
    assert login.status_code == 200, login.text
    return {"Authorization": f"Bearer {login.json()['access_token']}"}


@pytest.mark.asyncio
async def test_trigger_list_get_investigation_and_assistant_qa(client: httpx.AsyncClient) -> None:
    suffix = uuid.uuid4().hex[:8]
    admin_headers = await _register_admin(client, suffix)
    viewer_headers = await _create_viewer_headers(client, admin_headers, suffix)
    other_org_headers = await _register_admin(client, f"other-{suffix}")

    svc_resp = await client.post(
        "/api/v1/services",
        headers=admin_headers,
        json={"name": "Payment Service", "environment": "production", "tier": "tier1"},
    )
    assert svc_resp.status_code == 201
    service_id = svc_resp.json()["id"]

    # Configure threshold + emit telemetry burst that triggers a real incident
    rule_resp = await client.post(
        f"/api/v1/services/{service_id}/monitoring-configs",
        headers=admin_headers,
        json={
            "metric_name": "error_rate_percent",
            "operator": "gt",
            "threshold_value": 5.0,
            "window_seconds": 60,
            "severity": "critical",
        },
    )
    assert rule_resp.status_code == 201

    trace_id = uuid.uuid4().hex
    ev_resp = await client.post(
        "/api/v1/telemetry/events",
        headers=admin_headers,
        json={
            "events": [
                {
                    "service_id": service_id,
                    "event_type": "log",
                    "severity": "error",
                    "trace_id": trace_id,
                    "message": "Database connection pool exhausted: 20/20",
                    "attributes": {"fault": "db_exhaustion"},
                }
            ]
        },
    )
    assert ev_resp.status_code == 201

    metric_resp = await client.post(
        "/api/v1/telemetry/metrics",
        headers=admin_headers,
        json={
            "metrics": [
                {"service_id": service_id, "name": "error_rate_percent", "value": 22.5},
                {"service_id": service_id, "name": "db_pool_active", "value": 20.0},
            ]
        },
    )
    assert metric_resp.status_code == 201

    incidents_resp = await client.get("/api/v1/incidents", headers=admin_headers)
    assert incidents_resp.status_code == 200
    incident_id = incidents_resp.json()[0]["id"]

    # Viewer cannot trigger investigation (403)
    forbidden = await client.post(
        f"/api/v1/incidents/{incident_id}/investigate", headers=viewer_headers
    )
    assert forbidden.status_code == 403

    # Admin/operator triggers investigation -> 201 with verified DB pool RCA
    inv_resp = await client.post(
        f"/api/v1/incidents/{incident_id}/investigate", headers=admin_headers
    )
    assert inv_resp.status_code == 201, inv_resp.text
    report = inv_resp.json()
    report_id = report["id"]
    assert report["evidence_verified"] is True
    assert report["confidence_score"] >= 0.75
    assert "connection pool" in report["probable_root_cause"].lower()
    assert report["llm_provider"] == "mock-rule-based"
    assert report["tool_calls_count"] >= 5

    # Viewer CAN read investigations list and single report
    list_resp = await client.get(
        f"/api/v1/incidents/{incident_id}/investigations", headers=viewer_headers
    )
    assert list_resp.status_code == 200
    assert len(list_resp.json()) == 1
    assert list_resp.json()[0]["id"] == report_id

    get_resp = await client.get(f"/api/v1/investigations/{report_id}", headers=viewer_headers)
    assert get_resp.status_code == 200
    assert get_resp.json()["id"] == report_id

    # Tenant isolation: another org gets 404 on report & incident investigation
    cross_get = await client.get(f"/api/v1/investigations/{report_id}", headers=other_org_headers)
    assert cross_get.status_code == 404
    cross_trigger = await client.post(
        f"/api/v1/incidents/{incident_id}/investigate", headers=other_org_headers
    )
    assert cross_trigger.status_code == 404

    # AI Operations Assistant Q&A (viewer allowed, strictly tenant-scoped & cited)
    ask_resp = await client.post(
        "/api/v1/assistant/ask",
        headers=viewer_headers,
        json={
            "question": "Why is Payment Service failing right now?",
            "incident_id": incident_id,
        },
    )
    assert ask_resp.status_code == 200, ask_resp.text
    qa = ask_resp.json()
    assert qa["evidence_backed"] is True
    assert len(qa["citations"]) >= 3
    assert "connection pool" in qa["answer"].lower()

    # Cross-tenant assistant request referencing Org A's incident returns 404
    cross_ask = await client.post(
        "/api/v1/assistant/ask",
        headers=other_org_headers,
        json={"question": "Show me that incident", "incident_id": incident_id},
    )
    assert cross_ask.status_code == 404
