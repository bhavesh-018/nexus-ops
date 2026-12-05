"""Incident lifecycle management with strict tenant isolation and audit logging."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from redis.asyncio import Redis
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import NotFoundError
from app.models.enums import IncidentEventType, IncidentStatus
from app.models.identity import User
from app.models.incident import Incident, IncidentEvent
from app.models.service import Service
from app.schemas.incident import IncidentCreate, IncidentNoteCreate, IncidentUpdate
from app.services.alerting import refresh_service_health
from app.services.audit import record_audit
from app.services.realtime import publish_org_event
from app.services.service_registry import get_service


async def get_incident(
    session: AsyncSession, organization_id: uuid.UUID, incident_id: uuid.UUID
) -> Incident:
    result = await session.execute(
        select(Incident).where(
            Incident.id == incident_id, Incident.organization_id == organization_id
        )
    )
    incident = result.scalar_one_or_none()
    if incident is None:
        raise NotFoundError("incident not found")
    return incident


async def get_incident_with_events(
    session: AsyncSession, organization_id: uuid.UUID, incident_id: uuid.UUID
) -> tuple[Incident, list[IncidentEvent]]:
    incident = await get_incident(session, organization_id, incident_id)
    events_result = await session.execute(
        select(IncidentEvent)
        .where(IncidentEvent.incident_id == incident.id)
        .order_by(IncidentEvent.created_at.asc())
    )
    return incident, list(events_result.scalars())


async def list_incidents(
    session: AsyncSession,
    organization_id: uuid.UUID,
    *,
    status: str | None,
    severity: str | None,
    service_id: uuid.UUID | None,
    limit: int,
    offset: int,
) -> list[Incident]:
    query = select(Incident).where(Incident.organization_id == organization_id)
    if status:
        query = query.where(Incident.status == status)
    if severity:
        query = query.where(Incident.severity == severity)
    if service_id:
        query = query.where(Incident.service_id == service_id)
    query = query.order_by(Incident.started_at.desc()).limit(limit).offset(offset)
    return list((await session.execute(query)).scalars())


async def create_incident(
    session: AsyncSession,
    redis: Redis,
    actor: User,
    data: IncidentCreate,
    ip_address: str | None,
) -> Incident:
    service = await get_service(session, actor.organization_id, data.service_id)
    incident = Incident(
        organization_id=actor.organization_id,
        service_id=service.id,
        title=data.title,
        severity=data.severity.value,
        status=IncidentStatus.OPEN.value,
    )
    session.add(incident)
    await session.flush()

    session.add(
        IncidentEvent(
            incident_id=incident.id,
            event_type=IncidentEventType.CREATED.value,
            description=data.description or f"Incident opened manually by {actor.full_name}",
            payload={"actor_id": str(actor.id)},
        )
    )
    record_audit(
        session,
        organization_id=actor.organization_id,
        actor_id=actor.id,
        action="incident.created",
        resource_type="incident",
        resource_id=str(incident.id),
        details={"service_id": str(service.id), "severity": incident.severity},
        ip_address=ip_address,
    )
    new_status, active_count = await refresh_service_health(
        session, redis, service, has_telemetry=False
    )
    await session.commit()
    await session.refresh(incident)
    await publish_org_event(
        redis,
        actor.organization_id,
        "incident.created",
        {
            "incident_id": str(incident.id),
            "service_id": str(service.id),
            "title": incident.title,
            "severity": incident.severity,
            "status": incident.status,
            "service_status": new_status.value,
            "active_incidents": active_count,
        },
    )
    return incident


async def update_incident(
    session: AsyncSession,
    redis: Redis,
    actor: User,
    incident_id: uuid.UUID,
    data: IncidentUpdate,
    ip_address: str | None,
) -> Incident:
    incident = await get_incident(session, actor.organization_id, incident_id)
    changes = data.model_dump(exclude_unset=True, mode="json")

    if "assigned_to" in changes:
        assignee_id = data.assigned_to
        if assignee_id is not None:
            assignee = await session.get(User, assignee_id)
            if assignee is None or assignee.organization_id != actor.organization_id:
                raise NotFoundError("assignee not found")
        incident.assigned_to = assignee_id
        session.add(
            IncidentEvent(
                incident_id=incident.id,
                event_type=IncidentEventType.ASSIGNED.value,
                description=f"Assignee updated by {actor.full_name}",
                payload={"assigned_to": str(assignee_id) if assignee_id else None},
            )
        )

    if "severity" in changes and data.severity is not None:
        incident.severity = data.severity.value

    if "status" in changes and data.status is not None:
        old_status = incident.status
        new_status = data.status.value
        if old_status != new_status:
            incident.status = new_status
            if new_status == IncidentStatus.RESOLVED.value:
                incident.resolved_at = datetime.now(UTC)
            elif old_status == IncidentStatus.RESOLVED.value:
                incident.resolved_at = None
            session.add(
                IncidentEvent(
                    incident_id=incident.id,
                    event_type=IncidentEventType.STATUS_CHANGED.value,
                    description=data.note or f"Status changed from {old_status} to {new_status}",
                    payload={"from": old_status, "to": new_status, "actor_id": str(actor.id)},
                )
            )

    record_audit(
        session,
        organization_id=actor.organization_id,
        actor_id=actor.id,
        action="incident.updated",
        resource_type="incident",
        resource_id=str(incident.id),
        details={"changed_fields": sorted(changes)},
        ip_address=ip_address,
    )

    service = await session.get(Service, incident.service_id)
    new_status_val: str | None = None
    if service is not None:
        computed, _ = await refresh_service_health(session, redis, service, has_telemetry=False)
        new_status_val = computed.value

    await session.commit()
    await session.refresh(incident)
    await publish_org_event(
        redis,
        actor.organization_id,
        "incident.updated",
        {
            "incident_id": str(incident.id),
            "service_id": str(incident.service_id),
            "title": incident.title,
            "severity": incident.severity,
            "status": incident.status,
            "service_status": new_status_val,
        },
    )
    return incident


async def add_incident_note(
    session: AsyncSession,
    actor: User,
    incident_id: uuid.UUID,
    data: IncidentNoteCreate,
    ip_address: str | None,
) -> IncidentEvent:
    incident = await get_incident(session, actor.organization_id, incident_id)
    event = IncidentEvent(
        incident_id=incident.id,
        event_type=IncidentEventType.NOTE_ADDED.value,
        description=data.description,
        payload={**data.payload, "actor_id": str(actor.id)},
    )
    session.add(event)
    record_audit(
        session,
        organization_id=actor.organization_id,
        actor_id=actor.id,
        action="incident.note_added",
        resource_type="incident",
        resource_id=str(incident.id),
        ip_address=ip_address,
    )
    await session.commit()
    await session.refresh(event)
    return event
