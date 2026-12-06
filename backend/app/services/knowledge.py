"""Historical incident resolutions and operational knowledge base powered by pgvector HNSW."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from redis.asyncio import Redis
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.embeddings import create_embedding_provider
from app.core.config import Settings
from app.core.errors import NotFoundError
from app.models.enums import IncidentEventType, IncidentStatus
from app.models.identity import User
from app.models.incident import Incident, IncidentEvent
from app.models.knowledge import IncidentResolution, KnowledgeDocument
from app.models.service import Service
from app.schemas.knowledge import (
    IncidentResolutionCreate,
    IncidentResolutionOut,
    KnowledgeDocumentCreate,
    KnowledgeDocumentOut,
)
from app.services import alerting, realtime
from app.services import incidents as incident_service
from app.services.audit import record_audit


def _resolution_to_out(
    res: IncidentResolution,
    incident: Incident,
    service_name: str,
    similarity: float | None = None,
) -> IncidentResolutionOut:
    return IncidentResolutionOut(
        id=res.id,
        incident_id=res.incident_id,
        incident_title=incident.title,
        service_id=incident.service_id,
        service_name=service_name,
        severity=incident.severity,
        root_cause_confirmed=res.root_cause_confirmed,
        resolution_summary=res.resolution_summary,
        steps_taken=[str(s) for s in (res.steps_taken or [])],
        similarity_score=similarity,
        created_at=res.created_at,
    )


def _doc_to_out(
    doc: KnowledgeDocument, similarity: float | None = None
) -> KnowledgeDocumentOut:
    return KnowledgeDocumentOut(
        id=doc.id,
        organization_id=doc.organization_id,
        title=doc.title,
        doc_type=doc.doc_type,
        content=doc.content,
        metadata=doc.doc_metadata,
        similarity_score=similarity,
        created_at=doc.created_at,
    )


async def upsert_incident_resolution(
    session: AsyncSession,
    redis: Redis | None,
    settings: Settings,
    actor: User,
    incident_id: uuid.UUID,
    data: IncidentResolutionCreate,
    ip_address: str | None,
) -> IncidentResolutionOut:
    incident = await incident_service.get_incident(session, actor.organization_id, incident_id)
    service = await session.get(Service, incident.service_id)
    service_name = service.name if service else str(incident.service_id)

    embedder = create_embedding_provider(settings)
    embed_text = " ".join(
        [
            service_name,
            incident.title,
            data.root_cause_confirmed,
            data.resolution_summary,
            *data.steps_taken,
        ]
    )
    vector = await embedder.embed(embed_text)

    existing = (
        await session.execute(
            select(IncidentResolution).where(IncidentResolution.incident_id == incident.id)
        )
    ).scalar_one_or_none()

    if existing is None:
        resolution = IncidentResolution(
            incident_id=incident.id,
            root_cause_confirmed=data.root_cause_confirmed,
            resolution_summary=data.resolution_summary,
            steps_taken=data.steps_taken,
            embedding=vector,
        )
        session.add(resolution)
    else:
        existing.root_cause_confirmed = data.root_cause_confirmed
        existing.resolution_summary = data.resolution_summary
        existing.steps_taken = data.steps_taken
        existing.embedding = vector
        resolution = existing

    # Recording a confirmed resolution also closes the incident if it wasn't resolved yet.
    new_service_status: str | None = None
    if incident.status != IncidentStatus.RESOLVED.value:
        old_status = incident.status
        incident.status = IncidentStatus.RESOLVED.value
        incident.resolved_at = datetime.now(UTC)
        session.add(
            IncidentEvent(
                incident_id=incident.id,
                event_type=IncidentEventType.STATUS_CHANGED.value,
                description=f"Resolved with confirmed RCA: {data.root_cause_confirmed}",
                payload={"from": old_status, "to": "resolved", "actor_id": str(actor.id)},
            )
        )
        if service is not None and redis is not None:
            computed, _ = await alerting.refresh_service_health(
                session, redis, service, has_telemetry=False
            )
            new_service_status = computed.value

    await session.flush()
    record_audit(
        session,
        organization_id=actor.organization_id,
        actor_id=actor.id,
        action="incident.resolution_recorded",
        resource_type="incident_resolution",
        resource_id=str(resolution.id),
        details={"incident_id": str(incident.id)},
        ip_address=ip_address,
    )
    await session.commit()
    await session.refresh(resolution)

    if redis is not None and new_service_status is not None:
        await realtime.publish_org_event(
            redis,
            actor.organization_id,
            "incident.updated",
            {
                "incident_id": str(incident.id),
                "service_id": str(incident.service_id),
                "title": incident.title,
                "severity": incident.severity,
                "status": incident.status,
                "service_status": new_service_status,
            },
        )
    return _resolution_to_out(resolution, incident, service_name)


async def search_incident_resolutions(
    session: AsyncSession,
    settings: Settings | None,
    organization_id: uuid.UUID,
    *,
    query: str | None = None,
    limit: int = 10,
) -> list[IncidentResolutionOut]:
    limit = max(1, min(limit, 50))
    if query and query.strip():
        embedder = create_embedding_provider(settings)
        q_vec = await embedder.embed(query.strip())
        distance_expr = IncidentResolution.embedding.cosine_distance(q_vec).label("distance")
        stmt = (
            select(IncidentResolution, Incident, Service.name, distance_expr)
            .join(Incident, IncidentResolution.incident_id == Incident.id)
            .join(Service, Incident.service_id == Service.id)
            .where(Incident.organization_id == organization_id)
            .order_by(distance_expr.asc())
            .limit(limit)
        )
        rows = (await session.execute(stmt)).all()
        return [
            _resolution_to_out(
                res,
                inc,
                svc_name,
                similarity=round(max(0.0, min(1.0, 1.0 - float(dist))), 4),
            )
            for res, inc, svc_name, dist in rows
        ]

    stmt = (
        select(IncidentResolution, Incident, Service.name)
        .join(Incident, IncidentResolution.incident_id == Incident.id)
        .join(Service, Incident.service_id == Service.id)
        .where(Incident.organization_id == organization_id)
        .order_by(IncidentResolution.created_at.desc())
        .limit(limit)
    )
    rows = (await session.execute(stmt)).all()
    return [_resolution_to_out(res, inc, svc_name) for res, inc, svc_name in rows]


async def create_knowledge_document(
    session: AsyncSession,
    settings: Settings,
    actor: User,
    data: KnowledgeDocumentCreate,
    ip_address: str | None,
) -> KnowledgeDocumentOut:
    embedder = create_embedding_provider(settings)
    vector = await embedder.embed(f"{data.title} {data.doc_type.value} {data.content}")

    doc = KnowledgeDocument(
        organization_id=actor.organization_id,
        title=data.title,
        doc_type=data.doc_type.value,
        content=data.content,
        doc_metadata=data.metadata,
        embedding=vector,
    )
    session.add(doc)
    await session.flush()
    record_audit(
        session,
        organization_id=actor.organization_id,
        actor_id=actor.id,
        action="knowledge.created",
        resource_type="knowledge_document",
        resource_id=str(doc.id),
        details={"title": doc.title, "doc_type": doc.doc_type},
        ip_address=ip_address,
    )
    await session.commit()
    await session.refresh(doc)
    return _doc_to_out(doc)


async def search_knowledge_documents(
    session: AsyncSession,
    settings: Settings | None,
    organization_id: uuid.UUID,
    *,
    query: str | None = None,
    doc_type: str | None = None,
    limit: int = 10,
) -> list[KnowledgeDocumentOut]:
    limit = max(1, min(limit, 50))
    if query and query.strip():
        embedder = create_embedding_provider(settings)
        q_vec = await embedder.embed(query.strip())
        distance_expr = KnowledgeDocument.embedding.cosine_distance(q_vec).label("distance")
        stmt = select(KnowledgeDocument, distance_expr).where(
            KnowledgeDocument.organization_id == organization_id
        )
        if doc_type:
            stmt = stmt.where(KnowledgeDocument.doc_type == doc_type)
        stmt = stmt.order_by(distance_expr.asc()).limit(limit)
        rows = (await session.execute(stmt)).all()
        return [
            _doc_to_out(doc, similarity=round(max(0.0, min(1.0, 1.0 - float(dist))), 4))
            for doc, dist in rows
        ]

    stmt = select(KnowledgeDocument).where(KnowledgeDocument.organization_id == organization_id)
    if doc_type:
        stmt = stmt.where(KnowledgeDocument.doc_type == doc_type)
    stmt = stmt.order_by(KnowledgeDocument.created_at.desc()).limit(limit)
    docs = list((await session.execute(stmt)).scalars())
    return [_doc_to_out(d) for d in docs]


async def delete_knowledge_document(
    session: AsyncSession,
    actor: User,
    document_id: uuid.UUID,
    ip_address: str | None,
) -> None:
    doc = (
        await session.execute(
            select(KnowledgeDocument).where(
                KnowledgeDocument.id == document_id,
                KnowledgeDocument.organization_id == actor.organization_id,
            )
        )
    ).scalar_one_or_none()
    if doc is None:
        raise NotFoundError("knowledge document not found")

    record_audit(
        session,
        organization_id=actor.organization_id,
        actor_id=actor.id,
        action="knowledge.deleted",
        resource_type="knowledge_document",
        resource_id=str(doc.id),
        details={"title": doc.title},
        ip_address=ip_address,
    )
    await session.delete(doc)
    await session.commit()
