"""Integration tests for authenticated, tenant-scoped /ws/live WebSocket hub."""

from __future__ import annotations

import os

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from app.main import create_app
from tests.helpers import PASSWORD, unique_email

pytestmark = pytest.mark.skipif(
    os.getenv("RUN_INTEGRATION") != "1", reason="set RUN_INTEGRATION=1 to run"
)


def _register_sync(tc: TestClient, org_name: str) -> tuple[str, dict[str, str]]:
    resp = tc.post(
        "/api/v1/auth/register",
        json={
            "organization_name": org_name,
            "email": unique_email("ws"),
            "password": PASSWORD,
            "full_name": "WS Tester",
        },
    )
    assert resp.status_code == 201, resp.text
    token = resp.json()["access_token"]
    return token, {"Authorization": f"Bearer {token}"}


def test_ws_rejects_missing_or_invalid_token() -> None:
    app = create_app()
    with TestClient(app) as tc:
        with pytest.raises(WebSocketDisconnect) as exc_missing:
            with tc.websocket_connect("/ws/live"):
                pass
        assert exc_missing.value.code == 4401

        with pytest.raises(WebSocketDisconnect) as exc_bad:
            with tc.websocket_connect("/ws/live?token=not-a-valid-jwt"):
                pass
        assert exc_bad.value.code == 4401


def test_ws_delivers_live_org_scoped_events_only() -> None:
    app = create_app()
    with TestClient(app) as tc:
        token_a, headers_a = _register_sync(tc, "WS Org A")
        _, headers_b = _register_sync(tc, "WS Org B")

        svc_a = tc.post(
            "/api/v1/services",
            headers=headers_a,
            json={"name": "ws-payment-a", "environment": "production", "tier": "tier1"},
        ).json()
        svc_b = tc.post(
            "/api/v1/services",
            headers=headers_b,
            json={"name": "ws-payment-b", "environment": "production", "tier": "tier1"},
        ).json()

        with tc.websocket_connect(f"/ws/live?token={token_a}") as ws:
            handshake = ws.receive_json()
            assert handshake["type"] == "ws.connected"
            assert handshake["role"] == "admin"

            ws.send_text("ping")
            pong = ws.receive_json()
            assert pong["type"] == "pong"

            # Create an incident in Org B first (must NOT leak to Org A's socket),
            # then create an incident in Org A (MUST arrive immediately).
            res_b = tc.post(
                "/api/v1/incidents",
                headers=headers_b,
                json={"service_id": svc_b["id"], "title": "Org B private incident"},
            )
            assert res_b.status_code == 201

            res_a = tc.post(
                "/api/v1/incidents",
                headers=headers_a,
                json={
                    "service_id": svc_a["id"],
                    "title": "Org A live outage",
                    "severity": "critical",
                },
            )
            assert res_a.status_code == 201

            live_msg = ws.receive_json()
            assert live_msg["type"] == "incident.created"
            assert live_msg["data"]["title"] == "Org A live outage"
            assert live_msg["data"]["severity"] == "critical"
