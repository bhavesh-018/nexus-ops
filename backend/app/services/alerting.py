"""Threshold evaluation, incident deduplication, and service health status derivation."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from redis.asyncio import Redis
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.enums import IncidentEventType, IncidentStatus, Operator, ServiceStatus, Severity
from app.models.incident import Incident, IncidentEvent
from app.models.service import MonitoringConfig, Service
from app.models.telemetry import Metric
from app.services import health_cache

_SEVERITY_RANK = {
    Severity.INFO.value: 1,
    Severity.WARNING.value: 2,
    Severity.CRITICAL.value: 3,
}


def is_threshold_breached(operator: Operator | str, value: float, threshold: float) -> bool:
    op = Operator(operator)
    if op is Operator.GT:
        return value > threshold
    if op is Operator.GTE:
        return value >= threshold
    if op is Operator.LT:
        return value < threshold
    return value <= threshold


def severity_rank(severity: str) -> int:
    return _SEVERITY_RANK.get(severity, 0)


def build_dedup_key(service_id: uuid.UUID, metric_name: str) -> str:
    return f"{service_id}:{metric_name}"


def compute_service_status(active_severities: list[str], *, has_telemetry: bool) -> ServiceStatus:
    if Severity.CRITICAL.value in active_severities:
        return ServiceStatus.DOWN
    if active_severities:
        return ServiceStatus.DEGRADED
    if has_telemetry:
        return ServiceStatus.HEALTHY
    return ServiceStatus.UNKNOWN


async def refresh_service_health(
    session: AsyncSession,
    redis: Redis,
    service: Service,
    *,
    has_telemetry: bool = True,
) -> tuple[ServiceStatus, int]:
    """Recompute service status from active incidents and refresh the Redis hot health cache."""
    result = await session.execute(
        select(Incident.severity).where(
            Incident.service_id == service.id,
            Incident.status != IncidentStatus.RESOLVED.value,
        )
    )
    active_severities = list(result.scalars())
    new_status = compute_service_status(
        active_severities,
        has_telemetry=has_telemetry or service.status != ServiceStatus.UNKNOWN.value,
    )
    if service.status != new_status.value:
        service.status = new_status.value
    await health_cache.set_service_health(
        redis,
        service.id,
        status=new_status,
        active_incidents=len(active_severities),
        updated_at=datetime.now(UTC),
    )
    return new_status, len(active_severities)


async def _find_active_incident(
    session: AsyncSession, organization_id: uuid.UUID, dedup_key: str
) -> Incident | None:
    result = await session.execute(
        select(Incident).where(
            Incident.organization_id == organization_id,
            Incident.dedup_key == dedup_key,
            Incident.status != IncidentStatus.RESOLVED.value,
        )
    )
    return result.scalar_one_or_none()


async def evaluate_metrics_for_service(
    session: AsyncSession,
    redis: Redis,
    organization_id: uuid.UUID,
    service_id: uuid.UUID,
    metrics: list[Metric],
) -> list[Incident]:
    """Evaluate ingested metrics against enabled MonitoringConfigs and deduplicate incidents."""
    service = await session.get(Service, service_id)
    if service is None or service.organization_id != organization_id:
        return []

    rules_result = await session.execute(
        select(MonitoringConfig).where(
            MonitoringConfig.service_id == service_id,
            MonitoringConfig.enabled.is_(True),
        )
    )
    rules_by_metric: dict[str, list[MonitoringConfig]] = {}
    for rule in rules_result.scalars():
        rules_by_metric.setdefault(rule.metric_name, []).append(rule)

    # Sort rules highest-severity first so critical wins when both warning & critical trigger.
    for metric_rules in rules_by_metric.values():
        metric_rules.sort(key=lambda r: severity_rank(r.severity), reverse=True)

    touched: dict[uuid.UUID, Incident] = {}

    for metric in metrics:
        matching_rules = rules_by_metric.get(metric.name)
        if not matching_rules:
            continue
        breached_rule = next(
            (
                r
                for r in matching_rules
                if is_threshold_breached(r.operator, metric.value, r.threshold_value)
            ),
            None,
        )
        if breached_rule is None:
            continue

        dedup_key = build_dedup_key(service_id, metric.name)
        existing = await _find_active_incident(session, organization_id, dedup_key)
        description = (
            f"{metric.name} = {metric.value} breached threshold "
            f"{breached_rule.operator} {breached_rule.threshold_value}"
        )
        payload = {
            "metric_name": metric.name,
            "value": metric.value,
            "operator": breached_rule.operator,
            "threshold_value": breached_rule.threshold_value,
            "severity": breached_rule.severity,
        }

        if existing is not None:
            if severity_rank(breached_rule.severity) > severity_rank(existing.severity):
                existing.severity = breached_rule.severity
            session.add(
                IncidentEvent(
                    incident_id=existing.id,
                    event_type=IncidentEventType.THRESHOLD_BREACHED.value,
                    description=description,
                    payload=payload,
                )
            )
            touched[existing.id] = existing
            continue

        incident = Incident(
            organization_id=organization_id,
            service_id=service_id,
            title=f"{service.name}: {metric.name} threshold breached",
            severity=breached_rule.severity,
            status=IncidentStatus.OPEN.value,
            dedup_key=dedup_key,
        )
        try:
            async with session.begin_nested():
                session.add(incident)
                await session.flush()
                session.add(
                    IncidentEvent(
                        incident_id=incident.id,
                        event_type=IncidentEventType.CREATED.value,
                        description=description,
                        payload=payload,
                    )
                )
            touched[incident.id] = incident
        except IntegrityError:
            # Concurrent worker opened the active incident first; attach to it instead.
            existing = await _find_active_incident(session, organization_id, dedup_key)
            if existing is not None:
                session.add(
                    IncidentEvent(
                        incident_id=existing.id,
                        event_type=IncidentEventType.THRESHOLD_BREACHED.value,
                        description=description,
                        payload=payload,
                    )
                )
                touched[existing.id] = existing

    await refresh_service_health(session, redis, service, has_telemetry=bool(metrics))
    return list(touched.values())
