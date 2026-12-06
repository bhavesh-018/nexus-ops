"""Async Kafka AI investigation worker consuming `incident.created` events.

Runs the single stateful LangGraph investigation agent asynchronously, persists
`investigation_reports`, and broadcasts `investigation.completed` over Redis Pub/Sub.

Run locally or in Docker:
    python -m workers.ai_worker
"""

from __future__ import annotations

import asyncio
import json
import logging
import signal
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from aiokafka import AIOKafkaConsumer, AIOKafkaProducer
from pydantic import BaseModel, Field, ValidationError
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.ai.providers import LLMProvider
from app.core.config import Settings, get_settings
from app.core.errors import NotFoundError
from app.core.logging import configure_logging
from app.db.session import create_engine, create_session_factory
from app.services import investigations as investigation_service
from workers.telemetry_worker import EventPublisher, KafkaEventPublisher

logger = logging.getLogger(__name__)


class IncidentCreatedEnvelope(BaseModel):
    """Kafka message contract on the `incident.created` topic."""

    incident_id: uuid.UUID
    organization_id: uuid.UUID
    service_id: uuid.UUID | None = None
    idempotency_key: str | None = Field(default=None, max_length=200)


@dataclass(frozen=True)
class AIProcessResult:
    status: str  # "investigated" | "duplicate" | "dlq"
    attempts: int
    report_id: str | None = None
    error: str | None = None


class AIInvestigationProcessor:
    """Pipeline: parse -> Redis idempotency -> LangGraph investigation (retry) -> DLQ."""

    def __init__(
        self,
        *,
        session_factory: async_sessionmaker[AsyncSession],
        redis: Redis,
        publisher: EventPublisher,
        settings: Settings,
        provider: LLMProvider | None = None,
    ) -> None:
        self._session_factory = session_factory
        self._redis = redis
        self._publisher = publisher
        self._settings = settings
        self._provider = provider

    def _idempotency_key(self, raw_key: str) -> str:
        return f"idempotency:ai:{raw_key}"

    async def _send_to_dlq(
        self, *, error_type: str, error: str, raw_payload: str, key: str | None = None
    ) -> None:
        await self._publisher.send(
            self._settings.kafka_ai_dlq_topic,
            {
                "error_type": error_type,
                "error": error,
                "raw_payload": raw_payload[:10_000],
                "failed_at": datetime.now(UTC).isoformat(),
            },
            key=key,
        )

    async def _run_once(self, envelope: IncidentCreatedEnvelope) -> str:
        async with self._session_factory() as session:
            report = await investigation_service.run_and_persist_investigation(
                session,
                self._redis,
                self._settings,
                organization_id=envelope.organization_id,
                incident_id=envelope.incident_id,
                actor_id=None,
                ip_address=None,
                provider=self._provider,
            )
            return str(report.id)

    async def process_raw(self, raw: bytes | str) -> AIProcessResult:
        raw_text = raw.decode("utf-8", errors="replace") if isinstance(raw, bytes) else raw
        try:
            payload = json.loads(raw_text)
            envelope = IncidentCreatedEnvelope.model_validate(payload)
        except (json.JSONDecodeError, ValidationError) as exc:
            logger.warning("invalid incident.created payload routed to DLQ: %s", exc)
            await self._send_to_dlq(
                error_type="validation_error", error=str(exc), raw_payload=raw_text
            )
            return AIProcessResult(status="dlq", attempts=1, error=str(exc))

        idem_raw = envelope.idempotency_key or f"incident:{envelope.incident_id}"
        idem_key = self._idempotency_key(idem_raw)
        acquired = await self._redis.set(
            idem_key, "1", nx=True, ex=self._settings.worker_idempotency_ttl_seconds
        )
        if not acquired:
            logger.info("skipping duplicate AI investigation for %s", idem_raw)
            return AIProcessResult(status="duplicate", attempts=0)

        max_attempts = self._settings.worker_max_retries
        last_error = ""
        for attempt in range(1, max_attempts + 1):
            try:
                report_id = await self._run_once(envelope)
                return AIProcessResult(status="investigated", attempts=attempt, report_id=report_id)
            except NotFoundError as exc:
                logger.warning("non-retryable AI worker error routed to DLQ: %s", exc)
                await self._send_to_dlq(
                    error_type="not_found",
                    error=str(exc),
                    raw_payload=raw_text,
                    key=str(envelope.incident_id),
                )
                return AIProcessResult(status="dlq", attempts=attempt, error=str(exc))
            except Exception as exc:
                last_error = str(exc)
                logger.warning(
                    "AI investigation attempt %d/%d failed for incident %s: %s",
                    attempt,
                    max_attempts,
                    envelope.incident_id,
                    exc,
                )
                if attempt < max_attempts:
                    backoff = self._settings.worker_retry_base_seconds * (2 ** (attempt - 1))
                    await asyncio.sleep(backoff)

        await self._redis.delete(idem_key)
        await self._send_to_dlq(
            error_type="retries_exhausted",
            error=last_error,
            raw_payload=raw_text,
            key=str(envelope.incident_id),
        )
        return AIProcessResult(status="dlq", attempts=max_attempts, error=last_error)


async def run_worker() -> None:
    settings = get_settings()
    configure_logging(settings.log_level)

    engine = create_engine(settings)
    session_factory = create_session_factory(engine)
    redis = Redis.from_url(settings.redis_url)

    producer = AIOKafkaProducer(bootstrap_servers=settings.kafka_bootstrap_servers)
    consumer = AIOKafkaConsumer(
        settings.kafka_incident_topic,
        bootstrap_servers=settings.kafka_bootstrap_servers,
        group_id=settings.kafka_ai_consumer_group,
        enable_auto_commit=False,
        auto_offset_reset="earliest",
    )

    stop_event = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, stop_event.set)
        except NotImplementedError:
            pass

    await producer.start()
    await consumer.start()
    processor = AIInvestigationProcessor(
        session_factory=session_factory,
        redis=redis,
        publisher=KafkaEventPublisher(producer),
        settings=settings,
    )
    logger.info(
        "ai-worker started (bootstrap=%s, topic=%s, group=%s, provider=%s)",
        settings.kafka_bootstrap_servers,
        settings.kafka_incident_topic,
        settings.kafka_ai_consumer_group,
        settings.llm_provider,
    )

    try:
        while not stop_event.is_set():
            batches: dict[Any, list[Any]] = await consumer.getmany(timeout_ms=1000, max_records=10)
            for _tp, messages in batches.items():
                for msg in messages:
                    await processor.process_raw(msg.value)
                    await consumer.commit()
    finally:
        await consumer.stop()
        await producer.stop()
        await redis.aclose()
        await engine.dispose()
        logger.info("ai-worker stopped cleanly")


if __name__ == "__main__":
    asyncio.run(run_worker())
