"""Redis hot cache for service health status (fails open to PostgreSQL on Redis error)."""

from __future__ import annotations

import json
import logging
import uuid
from datetime import UTC, datetime
from typing import Any

from redis.asyncio import Redis
from redis.exceptions import RedisError

from app.models.enums import ServiceStatus

logger = logging.getLogger(__name__)

HEALTH_CACHE_TTL_SECONDS = 60


def _health_key(service_id: uuid.UUID) -> str:
    return f"health:service:{service_id}"


async def set_service_health(
    redis: Redis,
    service_id: uuid.UUID,
    *,
    status: ServiceStatus,
    active_incidents: int,
    updated_at: datetime | None = None,
) -> dict[str, Any]:
    ts = updated_at or datetime.now(UTC)
    payload: dict[str, Any] = {
        "service_id": str(service_id),
        "status": status.value,
        "active_incidents": active_incidents,
        "updated_at": ts.isoformat(),
    }
    try:
        await redis.set(_health_key(service_id), json.dumps(payload), ex=HEALTH_CACHE_TTL_SECONDS)
    except RedisError:
        logger.warning("redis health cache write failed for service %s", service_id, exc_info=True)
    return payload


async def get_service_health(redis: Redis, service_id: uuid.UUID) -> dict[str, Any] | None:
    try:
        raw = await redis.get(_health_key(service_id))
    except RedisError:
        logger.warning("redis health cache read failed for service %s", service_id, exc_info=True)
        return None
    if not raw:
        return None
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        return None
