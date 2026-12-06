"""Unit and integration tests for pgvector embeddings, historical resolutions, and knowledge RAG."""

from __future__ import annotations

import math
import os
import uuid

import httpx
import pytest

from app.ai.embeddings import DeterministicHashEmbeddingProvider
from app.models.knowledge import EMBEDDING_DIM


def _cosine(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b, strict=True))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    return dot / (na * nb) if na and nb else 0.0


def test_deterministic_embeddings_rank_semantically_similar_sre_text_higher() -> None:
    provider = DeterministicHashEmbeddingProvider()
    q = provider.embed_sync("postgres database connection pool exhausted errors")
    related = provider.embed_sync("PostgreSQL DB pool saturation caused payment 500 errors")
    unrelated = provider.embed_sync("TLS certificate rotation schedule for marketing static site")

    assert len(q) == EMBEDDING_DIM
    assert _cosine(q, related) > _cosine(q, unrelated) + 0.15


async def _register_admin(client: httpx.AsyncClient, suffix: str) -> dict[str, str]:
    resp = await client.post(
        "/api/v1/auth/register",
        json={
            "organization_name": f"RAG Org {suffix}",
            "email": f"rag-admin-{suffix}@example.com",
            "password": "StrongPassword123!",
            "full_name": "Ada Admin",
        },
    )
    assert resp.status_code == 201, resp.text
    return {"Authorization": f"Bearer {resp.json()['access_token']}"}


@pytest.mark.skipif(
    os.getenv("RUN_INTEGRATION") != "1",
    reason="requires Postgres+pgvector and Redis (set RUN_INTEGRATION=1)",
)
@pytest.mark.asyncio
async def test_pgvector_resolution_and_knowledge_semantic_search_and_isolation(
    client: httpx.AsyncClient,
) -> None:
    suffix = uuid.uuid4().hex[:8]
    headers_a = await _register_admin(client, suffix)
    headers_b = await _register_admin(client, f"other-{suffix}")

    svc = await client.post(
        "/api/v1/services",
        headers=headers_a,
        json={"name": "Payment Service", "environment": "production", "tier": "tier1"},
    )
    assert svc.status_code == 201
    service_id = svc.json()["id"]

    # Create two distinct incidents and record confirmed resolutions embedded in pgvector
    inc1 = (
        await client.post(
            "/api/v1/incidents",
            headers=headers_a,
            json={
                "service_id": service_id,
                "title": "Payment DB connection pool exhaustion",
                "severity": "critical",
            },
        )
    ).json()["id"]
    inc2 = (
        await client.post(
            "/api/v1/incidents",
            headers=headers_a,
            json={
                "service_id": service_id,
                "title": "Webhook TLS certificate expired",
                "severity": "warning",
            },
        )
    ).json()["id"]

    res1 = await client.post(
        f"/api/v1/incidents/{inc1}/resolution",
        headers=headers_a,
        json={
            "root_cause_confirmed": "PostgreSQL connection pool exhausted at 20/20 active conns",
            "resolution_summary": "Increased PgBouncer pool size to 60 and terminated idle txns.",
            "steps_taken": ["Inspected pg_stat_activity", "Scaled connection pool to 60"],
        },
    )
    assert res1.status_code == 201, res1.text

    # Recording a resolution also auto-closes the incident
    inc1_detail = (await client.get(f"/api/v1/incidents/{inc1}", headers=headers_a)).json()
    assert inc1_detail["status"] == "resolved"

    res2 = await client.post(
        f"/api/v1/incidents/{inc2}/resolution",
        headers=headers_a,
        json={
            "root_cause_confirmed": "Expired TLS leaf certificate on webhook ingress",
            "resolution_summary": "Rotated ACM certificate and reloaded Nginx.",
            "steps_taken": ["Issued new TLS cert", "Reloaded ingress"],
        },
    )
    assert res2.status_code == 201

    # Semantic search via pgvector should rank DB pool incident #1 ahead of TLS incident
    search_hist = await client.get(
        "/api/v1/history/incidents",
        headers=headers_a,
        params={"q": "database pool saturation postgres connection errors"},
    )
    assert search_hist.status_code == 200
    items = search_hist.json()
    assert len(items) == 2
    assert items[0]["incident_id"] == inc1
    assert items[0]["similarity_score"] > items[1]["similarity_score"]

    # Tenant isolation: Org B sees zero results from Org A
    other_hist = await client.get(
        "/api/v1/history/incidents",
        headers=headers_b,
        params={"q": "postgres pool"},
    )
    assert other_hist.status_code == 200
    assert other_hist.json() == []

    # Knowledge documents pgvector RAG CRUD + semantic search
    doc1 = await client.post(
        "/api/v1/knowledge",
        headers=headers_a,
        json={
            "title": "Payment DB Pool Runbook",
            "doc_type": "runbook",
            "content": "When postgres connection pool saturation occurs, inspect pg_stat_activity.",
            "metadata": {"service": "payment-service"},
        },
    )
    assert doc1.status_code == 201
    doc1_id = doc1.json()["id"]

    doc2 = await client.post(
        "/api/v1/knowledge",
        headers=headers_a,
        json={
            "title": "DNS Failover Architecture",
            "doc_type": "architecture",
            "content": "Route53 weighted records balance traffic across regions.",
        },
    )
    assert doc2.status_code == 201

    doc_search = await client.get(
        "/api/v1/knowledge",
        headers=headers_a,
        params={"q": "database connection pool postgres"},
    )
    assert doc_search.status_code == 200
    docs = doc_search.json()
    assert docs[0]["id"] == doc1_id
    assert docs[0]["similarity_score"] > docs[1]["similarity_score"]

    # Org B cannot delete Org A's knowledge doc
    del_b = await client.delete(f"/api/v1/knowledge/{doc1_id}", headers=headers_b)
    assert del_b.status_code == 404
    del_a = await client.delete(f"/api/v1/knowledge/{doc1_id}", headers=headers_a)
    assert del_a.status_code == 204
