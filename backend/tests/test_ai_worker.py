"""Unit and integration tests for Kafka ai-worker (idempotency, backoff retries, DLQ)."""

from __future__ import annotations

import json
import os
import uuid
from typing import Any
from unittest.mock import AsyncMock

import pytest
from redis.asyncio import Redis
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncEngine

from app.core.config import Settings, get_settings
from app.core.errors import NotFoundError
from app.db.session import create_session_factory
from app.models.identity import Organization
from app.models.incident import Incident
from app.models.investigation import InvestigationReport
from app.models.service import Service
from app.models.telemetry import Metric, TelemetryEvent
from workers.ai_worker import AIInvestigationProcessor


class _InMemoryPublisher:
    def __init__(self) -> None:
        self.sent: list[tuple[str, dict[str, Any], str | None]] = []

    async def send(self, topic: str, payload: dict[str, Any], key: str | None = None) -> None:
        self.sent.append((topic, payload, key))


class _FakeRedis:
    def __init__(self) -> None:
        self.keys: set[str] = set()

    async def set(self, key: str, value: str, nx: bool = False, ex: int | None = None) -> bool:
        if nx and key in self.keys:
            return False
        self.keys.add(key)
        return True

    async def delete(self, key: str) -> int:
        self.keys.discard(key)
        return 1


def _unit_settings() -> Settings:
    return Settings(
        database_url="postgresql+asyncpg://u:p@localhost:5432/db",
        redis_url="redis://localhost:6379/0",
        jwt_secret="a" * 40,
        worker_max_retries=3,
        worker_retry_base_seconds=0.01,
    )


@pytest.mark.asyncio
async def test_ai_worker_routes_malformed_json_to_dlq() -> None:
    publisher = _InMemoryPublisher()
    processor = AIInvestigationProcessor(
        session_factory=AsyncMock(),  # type: ignore[arg-type]
        redis=_FakeRedis(),  # type: ignore[arg-type]
        publisher=publisher,
        settings=_unit_settings(),
    )

    result = await processor.process_raw(b"{not-valid-json")
    assert result.status == "dlq"
    assert len(publisher.sent) == 1
    assert publisher.sent[0][0] == "ai.investigations.dlq"
    assert publisher.sent[0][1]["error_type"] == "validation_error"


@pytest.mark.asyncio
async def test_ai_worker_retries_transient_error_and_recovers() -> None:
    publisher = _InMemoryPublisher()
    redis = _FakeRedis()
    processor = AIInvestigationProcessor(
        session_factory=AsyncMock(),  # type: ignore[arg-type]
        redis=redis,  # type: ignore[arg-type]
        publisher=publisher,
        settings=_unit_settings(),
    )

    attempts = 0

    async def flaky_run(envelope: Any) -> str:
        nonlocal attempts
        attempts += 1
        if attempts < 2:
            raise RuntimeError("transient DB hiccup")
        return "rep-123"

    processor._run_once = flaky_run  # type: ignore[method-assign]
    payload = json.dumps(
        {
            "incident_id": str(uuid.uuid4()),
            "organization_id": str(uuid.uuid4()),
        }
    )

    res1 = await processor.process_raw(payload)
    assert res1.status == "investigated"
    assert res1.attempts == 2
    assert res1.report_id == "rep-123"
    assert publisher.sent == []

    # Second delivery with same incident_id is skipped via Redis idempotency
    res2 = await processor.process_raw(payload)
    assert res2.status == "duplicate"
    assert res2.attempts == 0


@pytest.mark.asyncio
async def test_ai_worker_routes_not_found_directly_to_dlq_without_retrying() -> None:
    publisher = _InMemoryPublisher()
    processor = AIInvestigationProcessor(
        session_factory=AsyncMock(),  # type: ignore[arg-type]
        redis=_FakeRedis(),  # type: ignore[arg-type]
        publisher=publisher,
        settings=_unit_settings(),
    )
    processor._run_once = AsyncMock(side_effect=NotFoundError("incident not found"))  # type: ignore[method-assign]

    payload = json.dumps(
        {
            "incident_id": str(uuid.uuid4()),
            "organization_id": str(uuid.uuid4()),
        }
    )
    res = await processor.process_raw(payload)
    assert res.status == "dlq"
    assert res.attempts == 1
    assert publisher.sent[0][1]["error_type"] == "not_found"


@pytest.mark.skipif(
    os.getenv("RUN_INTEGRATION") != "1",
    reason="requires Postgres and Redis (set RUN_INTEGRATION=1)",
)
@pytest.mark.asyncio
async def test_ai_worker_end_to_end_persists_report_and_deduplicates_replay(
    db_engine: AsyncEngine,
) -> None:
    settings = get_settings()
    session_factory = create_session_factory(db_engine)
    redis = Redis.from_url(settings.redis_url)
    publisher = _InMemoryPublisher()
    suffix = uuid.uuid4().hex[:8]

    try:
        async with session_factory() as session:
            org = Organization(name=f"Worker AI Org {suffix}", slug=f"worker-ai-{suffix}")
            session.add(org)
            await session.flush()

            svc = Service(
                organization_id=org.id,
                name="order-service",
                slug=f"order-service-{suffix}",
                environment="production",
                tier="tier1",
                status="degraded",
            )
            session.add(svc)
            await session.flush()

            inc = Incident(
                organization_id=org.id,
                service_id=svc.id,
                title="order-service upstream timeout surge",
                severity="critical",
                status="open",
            )
            session.add(inc)
            session.add_all(
                [
                    Metric(service_id=svc.id, name="latency_p95_ms", value=1200.0),
                    TelemetryEvent(
                        service_id=svc.id,
                        event_type="log",
                        severity="error",
                        message="504 Gateway Timeout calling payment-service",
                    ),
                ]
            )
            await session.commit()
            inc_id, org_id, svc_id = inc.id, org.id, svc.id

        processor = AIInvestigationProcessor(
            session_factory=session_factory,
            redis=redis,
            publisher=publisher,
            settings=settings,
        )
        raw = json.dumps(
            {
                "incident_id": str(inc_id),
                "organization_id": str(org_id),
                "service_id": str(svc_id),
                "idempotency_key": f"test-ai-{suffix}",
            }
        )

        first = await processor.process_raw(raw)
        assert first.status == "investigated"
        assert first.report_id is not None

        replay = await processor.process_raw(raw)
        assert replay.status == "duplicate"

        async with session_factory() as session:
            reports = list(
                (
                    await session.execute(
                        select(InvestigationReport).where(
                            InvestigationReport.incident_id == inc_id
                        )
                    )
                ).scalars()
            )
            assert len(reports) == 1
            assert reports[0].evidence_verified is True
            assert "timeout" in reports[0].probable_root_cause.lower()
    finally:
        await redis.aclose()
