"""Unit and integration tests for service_dependencies API and blast-radius propagation."""

from __future__ import annotations

import os
import uuid
from types import SimpleNamespace

import httpx
import pytest

from app.services.dependencies import compute_blast_radius


def test_compute_blast_radius_propagates_transitively_along_hard_edges_only() -> None:
    db_id, pay_id, ord_id, notif_id = uuid.uuid4(), uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    services = [
        SimpleNamespace(id=db_id, name="postgres-db", status="down"),
        SimpleNamespace(id=pay_id, name="payment-service", status="healthy"),
        SimpleNamespace(id=ord_id, name="order-service", status="healthy"),
        SimpleNamespace(id=notif_id, name="notification-service", status="healthy"),
    ]
    # order --(hard)--> payment --(hard)--> postgres-db
    # notification --(soft)--> order (should NOT propagate hard blast radius)
    edges = [
        SimpleNamespace(source_service_id=pay_id, target_service_id=db_id, criticality="hard"),
        SimpleNamespace(source_service_id=ord_id, target_service_id=pay_id, criticality="hard"),
        SimpleNamespace(source_service_id=notif_id, target_service_id=ord_id, criticality="soft"),
    ]

    reasons, reports = compute_blast_radius(services, edges)  # type: ignore[arg-type]
    assert len(reports) == 1
    assert reports[0].root_service_name == "postgres-db"
    assert set(reports[0].impacted_service_names) == {"payment-service", "order-service"}
    assert notif_id not in reasons
    assert pay_id in reasons and ord_id in reasons


async def _register_admin(client: httpx.AsyncClient, suffix: str) -> dict[str, str]:
    resp = await client.post(
        "/api/v1/auth/register",
        json={
            "organization_name": f"Dep Org {suffix}",
            "email": f"dep-admin-{suffix}@example.com",
            "password": "StrongPassword123!",
            "full_name": "Ada Admin",
        },
    )
    assert resp.status_code == 201, resp.text
    return {"Authorization": f"Bearer {resp.json()['access_token']}"}


@pytest.mark.skipif(
    os.getenv("RUN_INTEGRATION") != "1",
    reason="requires Postgres and Redis (set RUN_INTEGRATION=1)",
)
@pytest.mark.asyncio
async def test_dependency_crud_blast_radius_and_tenant_isolation(
    client: httpx.AsyncClient,
) -> None:
    suffix = uuid.uuid4().hex[:8]
    headers_a = await _register_admin(client, suffix)
    headers_b = await _register_admin(client, f"other-{suffix}")

    async def make_service(headers: dict[str, str], name: str) -> str:
        r = await client.post(
            "/api/v1/services",
            headers=headers,
            json={"name": name, "environment": "production", "tier": "tier1"},
        )
        assert r.status_code == 201
        return r.json()["id"]

    pay_id = await make_service(headers_a, "Payment Service")
    ord_id = await make_service(headers_a, "Order Service")
    notif_id = await make_service(headers_a, "Notification Service")
    foreign_id = await make_service(headers_b, "Foreign Service")

    # Self-dependency rejected (422)
    self_resp = await client.post(
        "/api/v1/dependencies",
        headers=headers_a,
        json={"source_service_id": ord_id, "target_service_id": ord_id},
    )
    assert self_resp.status_code == 422

    # Cross-tenant target rejected (404)
    cross_resp = await client.post(
        "/api/v1/dependencies",
        headers=headers_a,
        json={"source_service_id": ord_id, "target_service_id": foreign_id},
    )
    assert cross_resp.status_code == 404

    # Create edges: Order --(hard)--> Payment, Order --(soft)--> Notification
    edge1 = await client.post(
        "/api/v1/dependencies",
        headers=headers_a,
        json={
            "source_service_id": ord_id,
            "target_service_id": pay_id,
            "protocol": "http",
            "criticality": "hard",
        },
    )
    assert edge1.status_code == 201, edge1.text
    edge1_id = edge1.json()["id"]

    # Duplicate edge rejected (409)
    dup = await client.post(
        "/api/v1/dependencies",
        headers=headers_a,
        json={"source_service_id": ord_id, "target_service_id": pay_id},
    )
    assert dup.status_code == 409

    edge2 = await client.post(
        "/api/v1/dependencies",
        headers=headers_a,
        json={
            "source_service_id": ord_id,
            "target_service_id": notif_id,
            "protocol": "http",
            "criticality": "soft",
        },
    )
    assert edge2.status_code == 201

    # Trigger a critical incident on Payment Service so it becomes 'down'
    inc = await client.post(
        "/api/v1/incidents",
        headers=headers_a,
        json={
            "service_id": pay_id,
            "title": "Payment DB outage",
            "severity": "critical",
        },
    )
    assert inc.status_code == 201

    graph_resp = await client.get("/api/v1/dependencies/graph", headers=headers_a)
    assert graph_resp.status_code == 200
    graph = graph_resp.json()
    assert len(graph["nodes"]) == 3
    assert len(graph["edges"]) == 2
    assert len(graph["blast_radius"]) == 1
    assert graph["blast_radius"][0]["root_service_name"] == "Payment Service"
    assert graph["blast_radius"][0]["impacted_service_names"] == ["Order Service"]

    order_node = next(n for n in graph["nodes"] if n["id"] == ord_id)
    assert order_node["impacted_by_dependency"] is True

    # Org B cannot delete Org A's dependency edge
    foreign_del = await client.delete(f"/api/v1/dependencies/{edge1_id}", headers=headers_b)
    assert foreign_del.status_code == 404

    ok_del = await client.delete(f"/api/v1/dependencies/{edge1_id}", headers=headers_a)
    assert ok_del.status_code == 204
