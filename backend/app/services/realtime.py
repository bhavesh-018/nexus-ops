"""Tenant-scoped Redis Pub/Sub broadcaster powering the /ws/live WebSocket hub."""

from __future__ import annotations

import json
import logging
import uuid
from datetime import UTC, datetime
from typing import Any

from redis.asyncio import Redis
from redis.exceptions import RedisError

logger = logging.getLogger(__name__)


def org_channel(organization_id: uuid.UUID) -> str:
    return f"ws:org:{organization_id}"


async def publish_org_event(
    redis: Redis,
    organization_id: uuid.UUID,
    event_type: str,
    data: dict[str, Any],
) -> None:
    """Publish a real-time event for all WebSocket clients in one organization.

    Fails open on RedisError so a Pub/Sub hiccup never breaks API writes or worker commits.
    """
    payload = {
        "type": event_type,
        "organization_id": str(organization_id),
        "ts": datetime.now(UTC).isoformat(),
        "data": data,
    }
    try:
        await redis.publish(org_channel(organization_id), json.dumps(payload))
    except RedisError:
        logger.warning(
            "failed to publish realtime event %s for org %s",
            event_type,
            organization_id,
            exc_info=True,
        )
