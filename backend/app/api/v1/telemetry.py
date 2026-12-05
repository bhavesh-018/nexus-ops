import uuid
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Query, status

from app.api.deps import OperatorUser, RedisDep, SessionDep, ViewerUser
from app.models.enums import LogSeverity, TelemetryEventType
from app.schemas.telemetry import (
    MetricBatchCreate,
    MetricOut,
    MetricSummaryOut,
    TelemetryEventBatchCreate,
    TelemetryEventOut,
    TraceTimelineOut,
)
from app.services import alerting, realtime
from app.services import telemetry as telemetry_service

router = APIRouter(prefix="/telemetry", tags=["telemetry"])


@router.post("/events", response_model=list[TelemetryEventOut], status_code=status.HTTP_201_CREATED)
async def ingest_events(
    body: TelemetryEventBatchCreate, operator: OperatorUser, session: SessionDep
) -> list[TelemetryEventOut]:
    rows = await telemetry_service.ingest_events(session, operator, body.events)
    return [TelemetryEventOut.model_validate(row) for row in rows]


@router.get("/events", response_model=list[TelemetryEventOut])
async def list_events(
    user: ViewerUser,
    session: SessionDep,
    service_id: uuid.UUID | None = None,
    event_type: TelemetryEventType | None = None,
    severity: LogSeverity | None = None,
    trace_id: str | None = None,
    search: str | None = None,
    since: datetime | None = None,
    until: datetime | None = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> list[TelemetryEventOut]:
    rows = await telemetry_service.list_events(
        session,
        user.organization_id,
        service_id=service_id,
        event_type=event_type.value if event_type else None,
        severity=severity.value if severity else None,
        trace_id=trace_id,
        search=search,
        since=since,
        until=until,
        limit=limit,
        offset=offset,
    )
    return [TelemetryEventOut.model_validate(row) for row in rows]


@router.get("/traces/{trace_id}", response_model=TraceTimelineOut)
async def get_trace_timeline(
    trace_id: str, user: ViewerUser, session: SessionDep
) -> TraceTimelineOut:
    events = await telemetry_service.get_trace_timeline(session, user.organization_id, trace_id)
    services_involved = list(dict.fromkeys(e.service_id for e in events))
    return TraceTimelineOut(
        trace_id=trace_id,
        event_count=len(events),
        services_involved=services_involved,
        events=[TelemetryEventOut.model_validate(e) for e in events],
    )


@router.post("/metrics", response_model=list[MetricOut], status_code=status.HTTP_201_CREATED)
async def ingest_metrics(
    body: MetricBatchCreate,
    operator: OperatorUser,
    session: SessionDep,
    redis: RedisDep,
) -> list[MetricOut]:
    rows = await telemetry_service.ingest_metrics(session, operator, body.metrics)
    by_service: dict[uuid.UUID, list] = {}
    for row in rows:
        by_service.setdefault(row.service_id, []).append(row)
    touched_incidents = []
    for sid, svc_metrics in by_service.items():
        touched = await alerting.evaluate_metrics_for_service(
            session, redis, operator.organization_id, sid, svc_metrics
        )
        touched_incidents.extend(touched)
    await session.commit()
    for inc in touched_incidents:
        await realtime.publish_org_event(
            redis,
            operator.organization_id,
            "incident.updated",
            {
                "incident_id": str(inc.id),
                "service_id": str(inc.service_id),
                "title": inc.title,
                "severity": inc.severity,
                "status": inc.status,
            },
        )
    return [MetricOut.model_validate(row) for row in rows]


@router.get("/metrics", response_model=list[MetricOut])
async def list_metrics(
    user: ViewerUser,
    session: SessionDep,
    service_id: uuid.UUID | None = None,
    name: str | None = None,
    since: datetime | None = None,
    until: datetime | None = None,
    limit: Annotated[int, Query(ge=1, le=1000)] = 200,
) -> list[MetricOut]:
    rows = await telemetry_service.list_metrics(
        session,
        user.organization_id,
        service_id=service_id,
        name=name,
        since=since,
        until=until,
        limit=limit,
    )
    return [MetricOut.model_validate(row) for row in rows]


@router.get("/metrics/summary", response_model=list[MetricSummaryOut])
async def summarize_metrics(
    service_id: uuid.UUID,
    user: ViewerUser,
    session: SessionDep,
    since: datetime | None = None,
    until: datetime | None = None,
) -> list[MetricSummaryOut]:
    return await telemetry_service.summarize_metrics(
        session, user.organization_id, service_id, since=since, until=until
    )
