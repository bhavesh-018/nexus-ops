"""Authenticated, tenant-scoped WebSocket endpoint backed by Redis Pub/Sub."""

from __future__ import annotations

import asyncio
import json
import logging
from datetime import UTC, datetime

from fastapi import APIRouter, Query, WebSocket, WebSocketDisconnect
from redis.asyncio import Redis
from redis.exceptions import RedisError

from app.core.config import get_settings
from app.core.errors import AuthenticationError, ServiceUnavailableError
from app.core.security import TokenType, decode_token
from app.models.identity import User
from app.services.realtime import org_channel
from app.services.token_store import TokenStore

logger = logging.getLogger(__name__)

router = APIRouter(tags=["realtime"])

WS_CLOSE_UNAUTHORIZED = 4401


async def _authenticate_ws(websocket: WebSocket, token: str | None) -> User | None:
    raw = token
    if not raw:
        auth = websocket.headers.get("authorization", "")
        if auth.lower().startswith("bearer "):
            raw = auth[7:].strip()
    if not raw:
        return None

    settings = get_settings()
    try:
        claims = decode_token(raw, TokenType.ACCESS, settings)
    except AuthenticationError:
        return None

    redis: Redis = websocket.app.state.redis
    try:
        cutoff = await TokenStore(redis).revoked_before(claims.user_id)
    except ServiceUnavailableError:
        cutoff = None
    if cutoff is not None and claims.issued_at < cutoff:
        return None

    async with websocket.app.state.session_factory() as session:
        user = await session.get(User, claims.user_id)
    if user is None or not user.is_active:
        return None
    return user


@router.websocket("/ws/live")
async def live_updates(
    websocket: WebSocket,
    token: str | None = Query(default=None),
) -> None:
    """Stream real-time incident and service-health updates for the caller's organization."""
    user = await _authenticate_ws(websocket, token)
    if user is None:
        await websocket.close(code=WS_CLOSE_UNAUTHORIZED)
        return

    await websocket.accept()
    channel = org_channel(user.organization_id)
    redis: Redis = websocket.app.state.redis
    pubsub = redis.pubsub()

    try:
        await pubsub.subscribe(channel)
        await websocket.send_json(
            {
                "type": "ws.connected",
                "organization_id": str(user.organization_id),
                "role": user.role,
                "ts": datetime.now(UTC).isoformat(),
            }
        )

        async def forward_redis() -> None:
            while True:
                message = await pubsub.get_message(ignore_subscribe_messages=True, timeout=0.5)
                if message is None:
                    await asyncio.sleep(0.05)
                    continue
                data = message.get("data")
                if isinstance(data, bytes):
                    data = data.decode("utf-8", errors="replace")
                if isinstance(data, str):
                    try:
                        await websocket.send_json(json.loads(data))
                    except json.JSONDecodeError:
                        await websocket.send_text(data)

        async def listen_client() -> None:
            while True:
                text = await websocket.receive_text()
                if text.strip().lower() == "ping":
                    await websocket.send_json({"type": "pong", "ts": datetime.now(UTC).isoformat()})

        forward_task = asyncio.create_task(forward_redis())
        client_task = asyncio.create_task(listen_client())
        done, pending = await asyncio.wait(
            {forward_task, client_task}, return_when=asyncio.FIRST_COMPLETED
        )
        for task in pending:
            task.cancel()
            try:
                await task
            except (asyncio.CancelledError, WebSocketDisconnect):
                pass
        for task in done:
            exc = task.exception()
            if exc is not None and not isinstance(exc, WebSocketDisconnect):
                raise exc
    except (WebSocketDisconnect, RedisError):
        logger.info("websocket closed for org %s", user.organization_id)
    finally:
        try:
            await pubsub.unsubscribe(channel)
            await pubsub.aclose()
        except Exception:
            pass
