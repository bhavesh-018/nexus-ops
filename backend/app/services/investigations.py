"""Service layer for running, persisting, querying, and broadcasting AI investigations."""

from __future__ import annotations

import uuid

from redis.asyncio import Redis
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.agent import run_incident_investigation
from app.ai.providers import LLMProvider, create_llm_provider
from app.core.config import Settings
from app.core.errors import NotFoundError
from app.models.enums import IncidentEventType
from app.models.incident import Incident, IncidentEvent
from app.models.investigation import InvestigationReport
from app.services import incidents as incident_service
from app.services import realtime
from app.services.audit import record_audit


async def run_and_persist_investigation(
    session: AsyncSession,
    redis: Redis | None,
    settings: Settings,
    *,
    organization_id: uuid.UUID,
    incident_id: uuid.UUID,
    actor_id: uuid.UUID | None = None,
    ip_address: str | None = None,
    provider: LLMProvider | None = None,
) -> InvestigationReport:
    """Run the single LangGraph agent, persist the report, record audit/timeline, and push live."""
    active_provider = provider or create_llm_provider(settings)
    result = await run_incident_investigation(
        session,
        redis,
        organization_id=organization_id,
        incident_id=incident_id,
        provider=active_provider,
        max_steps=settings.ai_max_steps,
        max_reflection_retries=settings.ai_max_reflection_retries,
    )

    report = InvestigationReport(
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
    session.add(report)
    await session.flush()

    verified_label = "verified" if report.evidence_verified else "unconfirmed hypothesis"
    session.add(
        IncidentEvent(
            incident_id=incident_id,
            event_type=IncidentEventType.NOTE_ADDED.value,
            description=(
                f"AI investigation completed ({report.llm_provider}, {verified_label}, "
                f"confidence={int(round(report.confidence_score * 100))}%): "
                f"{report.probable_root_cause}"
            ),
            payload={
                "source": "ai_agent",
                "report_id": str(report.id),
                "evidence_verified": report.evidence_verified,
                "confidence_score": report.confidence_score,
                "tool_calls_count": report.tool_calls_count,
            },
        )
    )
    record_audit(
        session,
        organization_id=organization_id,
        actor_id=actor_id,
        action="incident.investigated",
        resource_type="incident",
        resource_id=str(incident_id),
        details={
            "report_id": str(report.id),
            "llm_provider": report.llm_provider,
            "evidence_verified": report.evidence_verified,
            "confidence_score": report.confidence_score,
            "tool_calls_count": report.tool_calls_count,
        },
        ip_address=ip_address,
    )
    await session.commit()
    await session.refresh(report)

    if redis is not None:
        await realtime.publish_org_event(
            redis,
            organization_id,
            "investigation.completed",
            {
                "report_id": str(report.id),
                "incident_id": str(incident_id),
                "evidence_verified": report.evidence_verified,
                "confidence_score": report.confidence_score,
                "probable_root_cause": report.probable_root_cause,
                "llm_provider": report.llm_provider,
            },
        )
    return report


async def list_incident_investigations(
    session: AsyncSession, organization_id: uuid.UUID, incident_id: uuid.UUID
) -> list[InvestigationReport]:
    await incident_service.get_incident(session, organization_id, incident_id)
    rows = (
        await session.execute(
            select(InvestigationReport)
            .where(InvestigationReport.incident_id == incident_id)
            .order_by(InvestigationReport.created_at.desc())
        )
    ).scalars()
    return list(rows)


async def get_investigation_report(
    session: AsyncSession, organization_id: uuid.UUID, report_id: uuid.UUID
) -> InvestigationReport:
    row = (
        await session.execute(
            select(InvestigationReport)
            .join(Incident, InvestigationReport.incident_id == Incident.id)
            .where(
                InvestigationReport.id == report_id,
                Incident.organization_id == organization_id,
            )
        )
    ).scalar_one_or_none()
    if row is None:
        raise NotFoundError("investigation report not found")
    return row
