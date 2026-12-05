"""Integration tests for the LangGraph AI Investigation Agent against real Postgres & Redis."""

from __future__ import annotations

import os
import uuid
from datetime import UTC, datetime

import pytest
from redis.asyncio import Redis
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncEngine

from app.ai.agent import UNCONFIRMED_PREFIX, run_incident_investigation
from app.ai.providers import MockRuleBasedProvider
from app.ai.tools import PlatformToolset
from app.core.config import get_settings
from app.core.errors import NotFoundError
from app.db.session import create_session_factory
from app.models.identity import Organization
from app.models.incident import Incident, IncidentEvent
from app.models.investigation import InvestigationReport
from app.models.service import MonitoringConfig, Service
from app.models.telemetry import Metric, TelemetryEvent

pytestmark = pytest.mark.skipif(
    os.getenv("RUN_INTEGRATION") != "1",
    reason="requires Postgres and Redis (set RUN_INTEGRATION=1)",
)


@pytest.mark.asyncio
async def test_mock_provider_runs_full_langgraph_loop_on_real_telemetry(
    db_engine: AsyncEngine,
) -> None:
    settings = get_settings()
    session_factory = create_session_factory(db_engine)
    redis = Redis.from_url(settings.redis_url)
    suffix = uuid.uuid4().hex[:8]
    trace_id = uuid.uuid4().hex

    try:
        async with session_factory() as session:
            org = Organization(name=f"AI Org {suffix}", slug=f"ai-org-{suffix}")
            session.add(org)
            await session.flush()

            svc = Service(
                organization_id=org.id,
                name="payment-service",
                slug=f"payment-service-{suffix}",
                environment="production",
                tier="tier1",
                status="down",
            )
            session.add(svc)
            await session.flush()

            session.add(
                MonitoringConfig(
                    service_id=svc.id,
                    metric_name="error_rate_percent",
                    operator="gt",
                    threshold_value=5.0,
                    window_seconds=60,
                    severity="critical",
                    enabled=True,
                )
            )
            # Prior resolved incident to verify historical cross-check retrieval
            prior = Incident(
                organization_id=org.id,
                service_id=svc.id,
                title="Payment service database connection pool exhaustion",
                severity="critical",
                status="resolved",
                resolved_at=datetime.now(UTC),
            )
            session.add(prior)
            await session.flush()
            session.add(
                IncidentEvent(
                    incident_id=prior.id,
                    event_type="note_added",
                    description="Increased Postgres pool size from 20 to 50.",
                )
            )

            active_inc = Incident(
                organization_id=org.id,
                service_id=svc.id,
                title="payment-service error_rate_percent breached threshold",
                severity="critical",
                status="open",
                dedup_key=f"rule:{suffix}",
            )
            session.add(active_inc)

            session.add_all(
                [
                    Metric(service_id=svc.id, name="error_rate_percent", value=24.0),
                    Metric(service_id=svc.id, name="latency_p95_ms", value=1120.0),
                    Metric(service_id=svc.id, name="db_pool_active", value=20.0),
                    TelemetryEvent(
                        service_id=svc.id,
                        event_type="log",
                        severity="error",
                        trace_id=trace_id,
                        message="Database connection pool exhausted: 20/20 active",
                        attributes={"fault": "db_exhaustion"},
                    ),
                ]
            )
            await session.commit()

            result = await run_incident_investigation(
                session,
                redis,
                organization_id=org.id,
                incident_id=active_inc.id,
                provider=MockRuleBasedProvider(),
            )

            assert result.evidence_verified is True
            assert result.llm_provider == "mock-rule-based"
            assert result.confidence_score >= 0.75
            assert "connection pool" in result.probable_root_cause.lower()
            assert result.tool_calls_count >= 5
            assert len(result.supporting_evidence) >= 3
            assert all(act.get("requires_approval") is True for act in result.recommended_actions)

            # Verify report persists cleanly into investigation_reports table
            row = InvestigationReport(
                incident_id=result.incident_id,
                summary=result.summary,
                affected_services=result.affected_services,
                timeline=result.timeline,
                probable_root_cause=result.probable_root_cause,
                supporting_evidence=result.supporting_evidence,
                confidence_score=result.confidence_score,
                recommended_actions=result.recommended_actions,
                evidence_verified=result.evidence_verified,
                tool_calls_count=result.tool_calls_count,
                reflection_retries=result.reflection_retries,
                llm_provider=result.llm_provider,
            )
            session.add(row)
            await session.commit()

            stored = (
                await session.execute(
                    select(InvestigationReport).where(InvestigationReport.id == row.id)
                )
            ).scalar_one()
            assert stored.evidence_verified is True
            assert stored.incident_id == active_inc.id
    finally:
        await redis.aclose()


@pytest.mark.asyncio
async def test_sparse_incident_flags_unconfirmed_hypothesis_and_respects_tenant_isolation(
    db_engine: AsyncEngine,
) -> None:
    settings = get_settings()
    session_factory = create_session_factory(db_engine)
    redis = Redis.from_url(settings.redis_url)
    suffix = uuid.uuid4().hex[:8]

    try:
        async with session_factory() as session:
            org_a = Organization(name=f"Org A {suffix}", slug=f"org-a-{suffix}")
            org_b = Organization(name=f"Org B {suffix}", slug=f"org-b-{suffix}")
            session.add_all([org_a, org_b])
            await session.flush()

            svc = Service(
                organization_id=org_a.id,
                name="notification-service",
                slug=f"notification-{suffix}",
                environment="staging",
                tier="tier2",
                status="healthy",
            )
            session.add(svc)
            await session.flush()

            # Manual incident with zero metrics and zero error logs
            sparse_inc = Incident(
                organization_id=org_a.id,
                service_id=svc.id,
                title="Customer reported slow email delivery",
                severity="warning",
                status="open",
            )
            session.add(sparse_inc)
            await session.commit()

            result = await run_incident_investigation(
                session,
                redis,
                organization_id=org_a.id,
                incident_id=sparse_inc.id,
                provider=MockRuleBasedProvider(),
            )
            # No anomalous runtime telemetry exists -> must NOT claim a confirmed root cause
            assert result.evidence_verified is False
            assert result.confidence_score <= 0.35
            assert result.probable_root_cause.startswith(UNCONFIRMED_PREFIX)

            # Tenant isolation: Org B cannot investigate Org A's incident or inspect Org A's service
            with pytest.raises(NotFoundError):
                await run_incident_investigation(
                    session,
                    redis,
                    organization_id=org_b.id,
                    incident_id=sparse_inc.id,
                )

            foreign_tools = PlatformToolset(session, redis, organization_id=org_b.id)
            health_res = await foreign_tools.get_service_health(str(svc.id))
            assert health_res.get("error") == "service not found"
    finally:
        await redis.aclose()
