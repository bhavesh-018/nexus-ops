"""Unit and integration tests for backend/workers/telemetry_worker.py."""

from __future__ import annotations

import json
import os
import uuid
from typing import Any

import httpx
import pytest
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncEngine

from app.core.config import Settings, get_settings
from app.db.session import create_session_factory
from tests.helpers import create_service, register_org
from workers.telemetry_worker import TelemetryEnvelope, TelemetryProcessor


class FakePublisher:
    def __init__(self) -> None:
        self.messages: list[tuple[str, dict[str, Any], str | None]] = []

    async def send(self, topic: str, payload: dict[str, Any], key: str | None = None) -> None:
        self.messages.append((topic, payload, key))


class FakeRedis:
    def __init__(self) -> None:
        self.store: dict[str, str] = {}
        self.published: list[tuple[str, str]] = []

    async def set(
        self, key: str, value: str, ex: int | None = None, nx: bool = False
    ) -> bool:
        if nx and key in self.store:
            return False
        self.store[key] = value
        return True

    async def delete(self, key: str) -> int:
        return 1 if self.store.pop(key, None) is not None else 0

    async def publish(self, channel: str, message: str) -> int:
        self.published.append((channel, message))
        return 1


def _unit_settings() -> Settings:
    return Settings(
        _env_file=None,  # type: ignore[call-arg]
        database_url="postgresql+asyncpg://u:p@localhost/db",
        redis_url="redis://localhost:6379/0",
        jwt_secret="x" * 40,
        worker_max_retries=3,
        worker_retry_base_seconds=0.001,
    )


async def test_poison_payloads_route_straight_to_dlq() -> None:
    pub = FakePublisher()
    processor = TelemetryProcessor(
        session_factory=None,  # type: ignore[arg-type]
        redis=FakeRedis(),  # type: ignore[arg-type]
        publisher=pub,
        settings=_unit_settings(),
    )

    bad_json = await processor.process_raw(b"{not-valid-json")
    bad_schema = await processor.process_raw(json.dumps({"idempotency_key": "k1"}).encode())

    assert bad_json.status == "dlq"
    assert bad_json.attempts == 1
    assert bad_schema.status == "dlq"
    assert len(pub.messages) == 2
    assert all(topic == "telemetry.dlq" for topic, _, _ in pub.messages)


async def test_transient_error_retries_with_backoff_and_recovers() -> None:
    pub = FakePublisher()
    fake_redis = FakeRedis()
    processor = TelemetryProcessor(
        session_factory=None,  # type: ignore[arg-type]
        redis=fake_redis,  # type: ignore[arg-type]
        publisher=pub,
        settings=_unit_settings(),
    )

    calls = 0

    async def flaky_persist(envelope: TelemetryEnvelope) -> tuple[str, list[dict[str, Any]]]:
        nonlocal calls
        calls += 1
        if calls < 3:
            raise RuntimeError("temporary DB timeout")
        return "healthy", []

    processor._persist_and_evaluate = flaky_persist  # type: ignore[method-assign]

    payload = json.dumps(
        {
            "idempotency_key": "idem-flaky-1",
            "organization_id": str(uuid.uuid4()),
            "service_id": str(uuid.uuid4()),
            "metrics": [{"name": "cpu_percent", "value": 40.0}],
        }
    ).encode()

    result = await processor.process_raw(payload)
    assert result.status == "processed"
    assert result.attempts == 3
    assert pub.messages == []
    assert len(fake_redis.published) == 1


async def test_exhausted_retries_routes_to_dlq_and_clears_idempotency_lock() -> None:
    pub = FakePublisher()
    fake_redis = FakeRedis()
    processor = TelemetryProcessor(
        session_factory=None,  # type: ignore[arg-type]
        redis=fake_redis,  # type: ignore[arg-type]
        publisher=pub,
        settings=_unit_settings(),
    )

    async def always_fail(envelope: TelemetryEnvelope) -> tuple[str, list[dict[str, Any]]]:
        raise RuntimeError("postgres down")

    processor._persist_and_evaluate = always_fail  # type: ignore[method-assign]

    payload = json.dumps(
        {
            "idempotency_key": "idem-fail-1",
            "organization_id": str(uuid.uuid4()),
            "service_id": str(uuid.uuid4()),
        }
    ).encode()

    result = await processor.process_raw(payload)
    assert result.status == "dlq"
    assert result.attempts == 3
    assert len(pub.messages) == 1
    assert pub.messages[0][0] == "telemetry.dlq"
    assert pub.messages[0][1]["error_type"] == "retries_exhausted"
    assert "idempotency:telemetry:idem-fail-1" not in fake_redis.store


@pytest.mark.skipif(os.getenv("RUN_INTEGRATION") != "1", reason="set RUN_INTEGRATION=1 to run")
async def test_worker_real_db_idempotency_incident_and_dlq(
    client: httpx.AsyncClient, db_engine: AsyncEngine
) -> None:
    admin = await register_org(client)
    me = (await client.get("/api/v1/auth/me", headers=admin.headers)).json()
    org_id = me["organization_id"]
    svc = await create_service(client, admin, "Worker Payment")
    sid = svc["id"]

    rule = await client.post(
        f"/api/v1/services/{sid}/monitoring-configs",
        headers=admin.headers,
        json={
            "metric_name": "error_rate_percent",
            "operator": "gt",
            "threshold_value": 5.0,
            "window_seconds": 60,
            "severity": "critical",
        },
    )
    assert rule.status_code == 201

    settings = get_settings().model_copy(
        update={"worker_max_retries": 2, "worker_retry_base_seconds": 0.01}
    )
    redis = Redis.from_url(settings.redis_url)
    pub = FakePublisher()
    processor = TelemetryProcessor(
        session_factory=create_session_factory(db_engine),
        redis=redis,
        publisher=pub,
        settings=settings,
    )

    try:
        idem = f"evt-{uuid.uuid4().hex}"
        envelope = json.dumps(
            {
                "idempotency_key": idem,
                "organization_id": org_id,
                "service_id": sid,
                "events": [
                    {
                        "severity": "error",
                        "trace_id": "cafe1234cafe1234cafe1234cafe1234",
                        "message": "db pool exhausted in worker stream",
                    }
                ],
                "metrics": [{"name": "error_rate_percent", "value": 19.5}],
            }
        ).encode()

        first = await processor.process_raw(envelope)
        assert first.status == "processed"
        assert first.incidents_touched == 1
        assert len(pub.messages) == 1
        assert pub.messages[0][0] == settings.kafka_incident_topic

        # Replaying the exact same message must be skipped cleanly by Redis idempotency.
        replay = await processor.process_raw(envelope)
        assert replay.status == "duplicate"
        assert replay.attempts == 0
        assert len(pub.messages) == 1

        incidents = (await client.get("/api/v1/incidents", headers=admin.headers)).json()
        assert len(incidents) == 1
        assert incidents[0]["severity"] == "critical"

        # Unknown service_id routes straight to DLQ as non-retryable (1 attempt).
        bad_svc = json.dumps(
            {
                "idempotency_key": f"bad-{uuid.uuid4().hex}",
                "organization_id": org_id,
                "service_id": str(uuid.uuid4()),
            }
        ).encode()
        dlq_res = await processor.process_raw(bad_svc)
        assert dlq_res.status == "dlq"
        assert dlq_res.attempts == 1
        assert pub.messages[-1][0] == settings.kafka_dlq_topic
    finally:
        await redis.aclose()
