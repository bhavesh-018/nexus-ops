import uuid
from datetime import UTC, datetime

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import NotFoundError
from app.models.identity import User
from app.models.service import Service
from app.models.telemetry import Metric, TelemetryEvent
from app.schemas.telemetry import MetricCreate, MetricSummaryOut, TelemetryEventCreate


async def _ensure_org_services(
    session: AsyncSession, organization_id: uuid.UUID, service_ids: set[uuid.UUID]
) -> None:
    """Ensure every referenced service belongs to the caller's organization."""
    if not service_ids:
        return
    result = await session.execute(
        select(Service.id).where(
            Service.organization_id == organization_id, Service.id.in_(service_ids)
        )
    )
    found = set(result.scalars())
    if found != service_ids:
        raise NotFoundError("service not found")


async def ingest_events(
    session: AsyncSession, actor: User, items: list[TelemetryEventCreate]
) -> list[TelemetryEvent]:
    await _ensure_org_services(session, actor.organization_id, {item.service_id for item in items})
    now = datetime.now(UTC)
    rows = [
        TelemetryEvent(
            service_id=item.service_id,
            event_type=item.event_type.value,
            severity=item.severity.value,
            trace_id=item.trace_id,
            message=item.message,
            attributes=item.attributes,
            occurred_at=item.occurred_at or now,
        )
        for item in items
    ]
    session.add_all(rows)
    await session.commit()
    return rows


async def list_events(
    session: AsyncSession,
    organization_id: uuid.UUID,
    *,
    service_id: uuid.UUID | None,
    event_type: str | None,
    severity: str | None,
    trace_id: str | None,
    search: str | None,
    since: datetime | None,
    until: datetime | None,
    limit: int,
    offset: int,
) -> list[TelemetryEvent]:
    query = (
        select(TelemetryEvent)
        .join(Service, TelemetryEvent.service_id == Service.id)
        .where(Service.organization_id == organization_id)
    )
    if service_id:
        query = query.where(TelemetryEvent.service_id == service_id)
    if event_type:
        query = query.where(TelemetryEvent.event_type == event_type)
    if severity:
        query = query.where(TelemetryEvent.severity == severity)
    if trace_id:
        query = query.where(TelemetryEvent.trace_id == trace_id)
    if search:
        query = query.where(TelemetryEvent.message.ilike(f"%{search}%"))
    if since:
        query = query.where(TelemetryEvent.occurred_at >= since)
    if until:
        query = query.where(TelemetryEvent.occurred_at <= until)
    query = query.order_by(TelemetryEvent.occurred_at.desc()).limit(limit).offset(offset)
    return list((await session.execute(query)).scalars())


async def get_trace_timeline(
    session: AsyncSession, organization_id: uuid.UUID, trace_id: str
) -> list[TelemetryEvent]:
    query = (
        select(TelemetryEvent)
        .join(Service, TelemetryEvent.service_id == Service.id)
        .where(Service.organization_id == organization_id, TelemetryEvent.trace_id == trace_id)
        .order_by(TelemetryEvent.occurred_at.asc())
    )
    events = list((await session.execute(query)).scalars())
    if not events:
        raise NotFoundError("trace not found")
    return events


async def ingest_metrics(
    session: AsyncSession, actor: User, items: list[MetricCreate]
) -> list[Metric]:
    await _ensure_org_services(session, actor.organization_id, {item.service_id for item in items})
    now = datetime.now(UTC)
    rows = [
        Metric(
            service_id=item.service_id,
            name=item.name,
            value=item.value,
            labels=item.labels,
            recorded_at=item.recorded_at or now,
        )
        for item in items
    ]
    session.add_all(rows)
    await session.commit()
    return rows


async def list_metrics(
    session: AsyncSession,
    organization_id: uuid.UUID,
    *,
    service_id: uuid.UUID | None,
    name: str | None,
    since: datetime | None,
    until: datetime | None,
    limit: int,
) -> list[Metric]:
    query = (
        select(Metric)
        .join(Service, Metric.service_id == Service.id)
        .where(Service.organization_id == organization_id)
    )
    if service_id:
        query = query.where(Metric.service_id == service_id)
    if name:
        query = query.where(Metric.name == name)
    if since:
        query = query.where(Metric.recorded_at >= since)
    if until:
        query = query.where(Metric.recorded_at <= until)
    query = query.order_by(Metric.recorded_at.desc()).limit(limit)
    return list((await session.execute(query)).scalars())


async def summarize_metrics(
    session: AsyncSession,
    organization_id: uuid.UUID,
    service_id: uuid.UUID,
    *,
    since: datetime | None,
    until: datetime | None,
) -> list[MetricSummaryOut]:
    await _ensure_org_services(session, organization_id, {service_id})

    agg_query = (
        select(
            Metric.name,
            func.count(Metric.id).label("cnt"),
            func.min(Metric.value).label("min_val"),
            func.max(Metric.value).label("max_val"),
            func.avg(Metric.value).label("avg_val"),
        )
        .where(Metric.service_id == service_id)
        .group_by(Metric.name)
        .order_by(Metric.name)
    )
    if since:
        agg_query = agg_query.where(Metric.recorded_at >= since)
    if until:
        agg_query = agg_query.where(Metric.recorded_at <= until)

    agg_rows = (await session.execute(agg_query)).all()
    if not agg_rows:
        return []

    # Latest point per metric name via PostgreSQL DISTINCT ON.
    latest_query = (
        select(Metric.name, Metric.value)
        .where(Metric.service_id == service_id)
        .distinct(Metric.name)
        .order_by(Metric.name, Metric.recorded_at.desc(), Metric.id.desc())
    )
    if since:
        latest_query = latest_query.where(Metric.recorded_at >= since)
    if until:
        latest_query = latest_query.where(Metric.recorded_at <= until)
    latest_by_name = {row.name: float(row.value) for row in (await session.execute(latest_query))}

    return [
        MetricSummaryOut(
            service_id=service_id,
            name=row.name,
            count=int(row.cnt),
            min=float(row.min_val),
            max=float(row.max_val),
            avg=round(float(row.avg_val), 4),
            latest=latest_by_name[row.name],
        )
        for row in agg_rows
    ]
