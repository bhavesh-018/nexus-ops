"""Async Kafka telemetry consumer with idempotency, retries, DLQ, and live Pub/Sub push.

Run locally or in Docker:
    python -m workers.telemetry_worker
"""

from __future__ import annotations

import asyncio
import json
import logging
import signal
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Protocol

from aiokafka import AIOKafkaConsumer, AIOKafkaProducer
from pydantic import BaseModel, Field, ValidationError
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings, get_settings
from app.core.logging import configure_logging
from app.db.session import create_engine, create_session_factory
from app.models.enums import LogSeverity, TelemetryEventType
from app.models.service import Service
from app.models.telemetry import Metric, TelemetryEvent
from app.services import alerting, realtime

logger = logging.getLogger(__name__)


class WorkerEventPayload(BaseModel):
    event_type: TelemetryEventType = TelemetryEventType.LOG
    severity: LogSeverity = LogSeverity.INFO
    trace_id: str | None = Field(default=None, max_length=64)
    message: str = Field(min_length=1, max_length=8000)
    attributes: dict[str, Any] = Field(default_factory=dict)
    occurred_at: datetime | None = None


class WorkerMetricPayload(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    value: float
    labels: dict[str, Any] = Field(default_factory=dict)
    recorded_at: datetime | None = None


class TelemetryEnvelope(BaseModel):
    """Normalized Kafka message contract on the `telemetry.events` topic."""

    idempotency_key: str = Field(min_length=1, max_length=200)
    organization_id: uuid.UUID
    service_id: uuid.UUID
    events: list[WorkerEventPayload] = Field(default_factory=list)
    metrics: list[WorkerMetricPayload] = Field(default_factory=list)


class EventPublisher(Protocol):
    async def send(self, topic: str, payload: dict[str, Any], key: str | None = None) -> None: ...


class KafkaEventPublisher:
    def __init__(self, producer: AIOKafkaProducer) -> None:
        self._producer = producer

    async def send(self, topic: str, payload: dict[str, Any], key: str | None = None) -> None:
        encoded = json.dumps(payload).encode("utf-8")
        encoded_key = key.encode("utf-8") if key else None
        await self._producer.send_and_wait(topic, value=encoded, key=encoded_key)


@dataclass(frozen=True)
class ProcessResult:
    status: str  # "processed" | "duplicate" | "dlq"
    attempts: int
    incidents_touched: int = 0
    error: str | None = None


class NonRetryableError(Exception):
    """Permanent payload or ownership error that should route straight to DLQ."""


class TelemetryProcessor:
    """Processing pipeline: parse -> idempotency -> persist/evaluate (retry) -> notify/DLQ."""

    def __init__(
        self,
        *,
        session_factory: async_sessionmaker[AsyncSession],
        redis: Redis,
        publisher: EventPublisher,
        settings: Settings,
    ) -> None:
        self._session_factory = session_factory
        self._redis = redis
        self._publisher = publisher
        self._settings = settings

    def _idempotency_key(self, raw_key: str) -> str:
        return f"idempotency:telemetry:{raw_key}"

    async def _send_to_dlq(
        self, *, error_type: str, error: str, raw_payload: str, key: str | None = None
    ) -> None:
        await self._publisher.send(
            self._settings.kafka_dlq_topic,
            {
                "error_type": error_type,
                "error": error,
                "raw_payload": raw_payload[:10_000],
                "failed_at": datetime.now(UTC).isoformat(),
            },
            key=key,
        )

    async def _persist_and_evaluate(
        self, envelope: TelemetryEnvelope
    ) -> tuple[str, list[dict[str, Any]]]:
        now = datetime.now(UTC)
        async with self._session_factory() as session:
            service = await session.get(Service, envelope.service_id)
            if service is None or service.organization_id != envelope.organization_id:
                raise NonRetryableError("service not found for organization")

            event_rows = [
                TelemetryEvent(
                    service_id=envelope.service_id,
                    event_type=ev.event_type.value,
                    severity=ev.severity.value,
                    trace_id=ev.trace_id,
                    message=ev.message,
                    attributes=ev.attributes,
                    occurred_at=ev.occurred_at or now,
                )
                for ev in envelope.events
            ]
            metric_rows = [
                Metric(
                    service_id=envelope.service_id,
                    name=m.name,
                    value=m.value,
                    labels=m.labels,
                    recorded_at=m.recorded_at or now,
                )
                for m in envelope.metrics
            ]
            if event_rows:
                session.add_all(event_rows)
            if metric_rows:
                session.add_all(metric_rows)
            await session.flush()

            touched = await alerting.evaluate_metrics_for_service(
                session,
                self._redis,
                envelope.organization_id,
                envelope.service_id,
                metric_rows,
            )
            await session.commit()

            incident_payloads = [
                {
                    "incident_id": str(inc.id),
                    "organization_id": str(inc.organization_id),
                    "service_id": str(inc.service_id),
                    "title": inc.title,
                    "severity": inc.severity,
                    "status": inc.status,
                    "dedup_key": inc.dedup_key,
                }
                for inc in touched
            ]
            return service.status, incident_payloads

    async def process_raw(self, raw_bytes: bytes) -> ProcessResult:
        raw_text = raw_bytes.decode("utf-8", errors="replace")
        try:
            envelope = TelemetryEnvelope.model_validate_json(raw_text)
        except ValidationError as exc:
            logger.warning("invalid telemetry payload routed to DLQ: %s", exc)
            await self._send_to_dlq(
                error_type="validation_error", error=str(exc), raw_payload=raw_text
            )
            return ProcessResult(status="dlq", attempts=1, error="validation_error")

        idem_key = self._idempotency_key(envelope.idempotency_key)
        claimed = await self._redis.set(
            idem_key, "1", ex=self._settings.worker_idempotency_ttl_seconds, nx=True
        )
        if not claimed:
            logger.info("skipping duplicate telemetry message %s", envelope.idempotency_key)
            return ProcessResult(status="duplicate", attempts=0)

        max_retries = self._settings.worker_max_retries
        last_error: Exception | None = None

        for attempt in range(1, max_retries + 1):
            try:
                service_status, incident_payloads = await self._persist_and_evaluate(envelope)
                for inc in incident_payloads:
                    await self._publisher.send(
                        self._settings.kafka_incident_topic,
                        inc,
                        key=inc["service_id"],
                    )
                    await realtime.publish_org_event(
                        self._redis, envelope.organization_id, "incident.created", inc
                    )
                await realtime.publish_org_event(
                    self._redis,
                    envelope.organization_id,
                    "service.health_updated",
                    {"service_id": str(envelope.service_id), "status": service_status},
                )
                return ProcessResult(
                    status="processed",
                    attempts=attempt,
                    incidents_touched=len(incident_payloads),
                )
            except NonRetryableError as exc:
                await self._redis.delete(idem_key)
                await self._send_to_dlq(
                    error_type="non_retryable",
                    error=str(exc),
                    raw_payload=raw_text,
                    key=envelope.idempotency_key,
                )
                return ProcessResult(status="dlq", attempts=attempt, error=str(exc))
            except Exception as exc:
                last_error = exc
                logger.warning(
                    "transient error processing %s (attempt %d/%d): %s",
                    envelope.idempotency_key,
                    attempt,
                    max_retries,
                    exc,
                )
                if attempt < max_retries:
                    delay = self._settings.worker_retry_base_seconds * (2 ** (attempt - 1))
                    await asyncio.sleep(delay)

        await self._redis.delete(idem_key)
        await self._send_to_dlq(
            error_type="retries_exhausted",
            error=str(last_error),
            raw_payload=raw_text,
            key=envelope.idempotency_key,
        )
        return ProcessResult(status="dlq", attempts=max_retries, error=str(last_error))


async def run_worker() -> None:
    settings = get_settings()
    configure_logging(settings.log_level)

    engine = create_engine(settings)
    session_factory = create_session_factory(engine)
    redis = Redis.from_url(settings.redis_url)

    consumer = AIOKafkaConsumer(
        settings.kafka_telemetry_topic,
        bootstrap_servers=settings.kafka_bootstrap_servers,
        group_id=settings.kafka_consumer_group,
        enable_auto_commit=False,
        auto_offset_reset="earliest",
    )
    producer = AIOKafkaProducer(bootstrap_servers=settings.kafka_bootstrap_servers)

    stop_event = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, stop_event.set)
        except NotImplementedError:
            pass

    await producer.start()
    await consumer.start()
    processor = TelemetryProcessor(
        session_factory=session_factory,
        redis=redis,
        publisher=KafkaEventPublisher(producer),
        settings=settings,
    )
    logger.info(
        "telemetry-worker started (bootstrap=%s, topic=%s, group=%s)",
        settings.kafka_bootstrap_servers,
        settings.kafka_telemetry_topic,
        settings.kafka_consumer_group,
    )

    try:
        while not stop_event.is_set():
            batches = await consumer.getmany(timeout_ms=1000, max_records=50)
            for records in batches.values():
                for msg in records:
                    if msg.value is not None:
                        await processor.process_raw(msg.value)
            if batches:
                await consumer.commit()
    finally:
        await consumer.stop()
        await producer.stop()
        await redis.aclose()
        await engine.dispose()
        logger.info("telemetry-worker stopped")


if __name__ == "__main__":
    asyncio.run(run_worker())
