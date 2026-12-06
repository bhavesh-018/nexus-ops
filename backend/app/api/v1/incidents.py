import uuid
from typing import Annotated

from fastapi import APIRouter, Query, status

from app.api.deps import ClientIp, OperatorUser, RedisDep, SessionDep, SettingsDep, ViewerUser
from app.models.enums import IncidentStatus, Severity
from app.schemas.incident import (
    IncidentCreate,
    IncidentDetailOut,
    IncidentEventOut,
    IncidentNoteCreate,
    IncidentOut,
    IncidentUpdate,
)
from app.schemas.investigation import InvestigationReportOut
from app.services import incidents as incident_service
from app.services import investigations as investigation_service

router = APIRouter(prefix="/incidents", tags=["incidents"])


@router.get("", response_model=list[IncidentOut])
async def list_incidents(
    user: ViewerUser,
    session: SessionDep,
    status: IncidentStatus | None = None,
    severity: Severity | None = None,
    service_id: uuid.UUID | None = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> list[IncidentOut]:
    rows = await incident_service.list_incidents(
        session,
        user.organization_id,
        status=status.value if status else None,
        severity=severity.value if severity else None,
        service_id=service_id,
        limit=limit,
        offset=offset,
    )
    return [IncidentOut.model_validate(row) for row in rows]


@router.post("", response_model=IncidentOut, status_code=status.HTTP_201_CREATED)
async def create_incident(
    body: IncidentCreate,
    operator: OperatorUser,
    session: SessionDep,
    redis: RedisDep,
    ip: ClientIp,
) -> IncidentOut:
    incident = await incident_service.create_incident(session, redis, operator, body, ip)
    return IncidentOut.model_validate(incident)


@router.get("/{incident_id}", response_model=IncidentDetailOut)
async def get_incident(
    incident_id: uuid.UUID, user: ViewerUser, session: SessionDep
) -> IncidentDetailOut:
    incident, events = await incident_service.get_incident_with_events(
        session, user.organization_id, incident_id
    )
    base = IncidentOut.model_validate(incident)
    return IncidentDetailOut(
        **base.model_dump(),
        events=[IncidentEventOut.model_validate(e) for e in events],
    )


@router.patch("/{incident_id}", response_model=IncidentOut)
async def update_incident(
    incident_id: uuid.UUID,
    body: IncidentUpdate,
    operator: OperatorUser,
    session: SessionDep,
    redis: RedisDep,
    ip: ClientIp,
) -> IncidentOut:
    incident = await incident_service.update_incident(
        session, redis, operator, incident_id, body, ip
    )
    return IncidentOut.model_validate(incident)


@router.post(
    "/{incident_id}/events",
    response_model=IncidentEventOut,
    status_code=status.HTTP_201_CREATED,
)
async def add_incident_note(
    incident_id: uuid.UUID,
    body: IncidentNoteCreate,
    operator: OperatorUser,
    session: SessionDep,
    ip: ClientIp,
) -> IncidentEventOut:
    event = await incident_service.add_incident_note(session, operator, incident_id, body, ip)
    return IncidentEventOut.model_validate(event)


@router.post(
    "/{incident_id}/investigate",
    response_model=InvestigationReportOut,
    status_code=status.HTTP_201_CREATED,
)
async def trigger_incident_investigation(
    incident_id: uuid.UUID,
    operator: OperatorUser,
    session: SessionDep,
    redis: RedisDep,
    settings: SettingsDep,
    ip: ClientIp,
) -> InvestigationReportOut:
    report = await investigation_service.run_and_persist_investigation(
        session,
        redis,
        settings,
        organization_id=operator.organization_id,
        incident_id=incident_id,
        actor_id=operator.id,
        ip_address=ip,
    )
    return InvestigationReportOut.model_validate(report)


@router.get("/{incident_id}/investigations", response_model=list[InvestigationReportOut])
async def list_incident_investigations(
    incident_id: uuid.UUID,
    user: ViewerUser,
    session: SessionDep,
) -> list[InvestigationReportOut]:
    rows = await investigation_service.list_incident_investigations(
        session, user.organization_id, incident_id
    )
    return [InvestigationReportOut.model_validate(row) for row in rows]
