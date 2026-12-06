"""Service dependency graph CRUD and upstream failure-propagation blast-radius analysis."""

from __future__ import annotations

import uuid
from collections import deque
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import ConflictError, DomainError, NotFoundError
from app.models.dependency import ServiceDependency
from app.models.enums import DependencyCriticality, IncidentStatus, ServiceStatus
from app.models.identity import User
from app.models.incident import Incident
from app.models.service import Service
from app.schemas.dependency import (
    BlastRadiusReport,
    DependencyCreate,
    DependencyGraphOut,
    DependencyOut,
    GraphServiceNode,
)
from app.services.audit import record_audit
from app.services.service_registry import get_service


async def create_dependency(
    session: AsyncSession,
    actor: User,
    data: DependencyCreate,
    ip_address: str | None,
) -> ServiceDependency:
    if data.source_service_id == data.target_service_id:
        raise DomainError("a service cannot depend on itself")

    # Verify both endpoints exist inside the caller's organization.
    await get_service(session, actor.organization_id, data.source_service_id)
    await get_service(session, actor.organization_id, data.target_service_id)

    dep = ServiceDependency(
        source_service_id=data.source_service_id,
        target_service_id=data.target_service_id,
        protocol=data.protocol.value,
        criticality=data.criticality.value,
    )
    session.add(dep)
    try:
        await session.flush()
    except IntegrityError as exc:
        await session.rollback()
        raise ConflictError("dependency edge already exists between these services") from exc

    record_audit(
        session,
        organization_id=actor.organization_id,
        actor_id=actor.id,
        action="dependency.created",
        resource_type="service_dependency",
        resource_id=str(dep.id),
        details={
            "source_service_id": str(dep.source_service_id),
            "target_service_id": str(dep.target_service_id),
            "protocol": dep.protocol,
            "criticality": dep.criticality,
        },
        ip_address=ip_address,
    )
    await session.commit()
    await session.refresh(dep)
    return dep


async def delete_dependency(
    session: AsyncSession,
    actor: User,
    dependency_id: uuid.UUID,
    ip_address: str | None,
) -> None:
    row = (
        await session.execute(
            select(ServiceDependency)
            .join(Service, ServiceDependency.source_service_id == Service.id)
            .where(
                ServiceDependency.id == dependency_id,
                Service.organization_id == actor.organization_id,
            )
        )
    ).scalar_one_or_none()
    if row is None:
        raise NotFoundError("service dependency not found")

    record_audit(
        session,
        organization_id=actor.organization_id,
        actor_id=actor.id,
        action="dependency.deleted",
        resource_type="service_dependency",
        resource_id=str(row.id),
        details={
            "source_service_id": str(row.source_service_id),
            "target_service_id": str(row.target_service_id),
        },
        ip_address=ip_address,
    )
    await session.delete(row)
    await session.commit()


def compute_blast_radius(
    services: list[Service],
    edges: list[ServiceDependency],
) -> tuple[dict[uuid.UUID, str], list[BlastRadiusReport]]:
    """Compute transitive upstream impact from every degraded/down service along hard edges.

    Edge direction: `source` depends on `target` (`source -> target`).
    Failure propagation travels in reverse: if `target` fails, every `source` with a `hard`
    dependency on `target` is impacted, and recursively any service hard-depending on `source`.
    """
    svc_by_id = {s.id: s for s in services}
    hard_callers: dict[uuid.UUID, list[uuid.UUID]] = {}
    for edge in edges:
        if edge.criticality == DependencyCriticality.HARD.value:
            hard_callers.setdefault(edge.target_service_id, []).append(edge.source_service_id)

    impact_reasons: dict[uuid.UUID, str] = {}
    reports: list[BlastRadiusReport] = []

    for svc in services:
        if svc.status not in (ServiceStatus.DEGRADED.value, ServiceStatus.DOWN.value):
            continue
        visited: set[uuid.UUID] = {svc.id}
        impacted_ids: list[uuid.UUID] = []
        queue: deque[uuid.UUID] = deque([svc.id])

        while queue:
            curr = queue.popleft()
            for caller_id in hard_callers.get(curr, []):
                if caller_id not in visited and caller_id in svc_by_id:
                    visited.add(caller_id)
                    impacted_ids.append(caller_id)
                    impact_reasons.setdefault(
                        caller_id,
                        f"Hard dependency on {svc.status} service '{svc.name}'",
                    )
                    queue.append(caller_id)

        reports.append(
            BlastRadiusReport(
                root_service_id=svc.id,
                root_service_name=svc.name,
                root_status=ServiceStatus(svc.status),
                impacted_service_ids=impacted_ids,
                impacted_service_names=[svc_by_id[i].name for i in impacted_ids],
            )
        )

    return impact_reasons, reports


async def build_dependency_graph(
    session: AsyncSession, organization_id: uuid.UUID
) -> DependencyGraphOut:
    services = list(
        (
            await session.execute(
                select(Service)
                .where(Service.organization_id == organization_id)
                .order_by(Service.name.asc())
            )
        ).scalars()
    )
    svc_ids = [s.id for s in services]
    if not svc_ids:
        return DependencyGraphOut(nodes=[], edges=[], blast_radius=[])

    edges = list(
        (
            await session.execute(
                select(ServiceDependency)
                .where(
                    ServiceDependency.source_service_id.in_(svc_ids),
                    ServiceDependency.target_service_id.in_(svc_ids),
                )
                .order_by(ServiceDependency.created_at.asc())
            )
        ).scalars()
    )

    incident_counts_rows = (
        await session.execute(
            select(Incident.service_id, func.count(Incident.id))
            .where(
                Incident.organization_id == organization_id,
                Incident.status != IncidentStatus.RESOLVED.value,
            )
            .group_by(Incident.service_id)
        )
    ).all()
    active_by_service = {sid: int(cnt) for sid, cnt in incident_counts_rows}

    impact_reasons, blast_reports = compute_blast_radius(services, edges)
    nodes = [
        GraphServiceNode(
            id=svc.id,
            name=svc.name,
            slug=svc.slug,
            environment=svc.environment,
            tier=svc.tier,
            status=svc.status,
            active_incidents=active_by_service.get(svc.id, 0),
            impacted_by_dependency=svc.id in impact_reasons,
            impact_reason=impact_reasons.get(svc.id),
        )
        for svc in services
    ]
    return DependencyGraphOut(
        nodes=nodes,
        edges=[DependencyOut.model_validate(e) for e in edges],
        blast_radius=blast_reports,
    )


async def inspect_service_dependencies(
    session: AsyncSession, organization_id: uuid.UUID, service_id: uuid.UUID
) -> dict[str, Any]:
    """Return upstream callers, downstream targets, and transitive blast radius for one service."""
    graph = await build_dependency_graph(session, organization_id)
    node_map = {n.id: n for n in graph.nodes}
    target = node_map.get(service_id)
    if target is None:
        return {"error": "service not found", "has_signal": False}

    upstream = [
        {
            "service_id": str(e.source_service_id),
            "service_name": node_map[e.source_service_id].name,
            "status": node_map[e.source_service_id].status.value,
            "protocol": e.protocol.value,
            "criticality": e.criticality.value,
        }
        for e in graph.edges
        if e.target_service_id == service_id and e.source_service_id in node_map
    ]
    downstream = [
        {
            "service_id": str(e.target_service_id),
            "service_name": node_map[e.target_service_id].name,
            "status": node_map[e.target_service_id].status.value,
            "protocol": e.protocol.value,
            "criticality": e.criticality.value,
        }
        for e in graph.edges
        if e.source_service_id == service_id and e.target_service_id in node_map
    ]

    # Transitive upstream blast radius if this service degrades/fails
    hard_callers: dict[uuid.UUID, list[uuid.UUID]] = {}
    for e in graph.edges:
        if e.criticality == DependencyCriticality.HARD:
            hard_callers.setdefault(e.target_service_id, []).append(e.source_service_id)
    visited: set[uuid.UUID] = {service_id}
    blast_names: list[str] = []
    q: deque[uuid.UUID] = deque([service_id])
    while q:
        curr = q.popleft()
        for caller_id in hard_callers.get(curr, []):
            if caller_id not in visited and caller_id in node_map:
                visited.add(caller_id)
                blast_names.append(node_map[caller_id].name)
                q.append(caller_id)

    unhealthy_downstream = [d for d in downstream if d["status"] in ("degraded", "down")]
    has_signal = len(unhealthy_downstream) > 0 or len(blast_names) > 0
    return {
        "service_id": str(target.id),
        "service_name": target.name,
        "upstream": upstream,
        "downstream": downstream,
        "blast_radius_services": blast_names,
        "unhealthy_downstream": unhealthy_downstream,
        "graph_available": len(graph.edges) > 0,
        "has_signal": has_signal,
        "summary": (
            f"Service '{target.name}' has {len(upstream)} upstream caller(s), "
            f"{len(downstream)} downstream dependency(ies) "
            f"({len(unhealthy_downstream)} unhealthy), and a hard blast radius of "
            f"{len(blast_names)} service(s)."
        ),
    }
