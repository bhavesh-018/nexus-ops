"""Historical incident resolutions and pgvector operational knowledge base endpoints."""

import uuid
from typing import Annotated

from fastapi import APIRouter, Query, Response, status

from app.api.deps import ClientIp, OperatorUser, RedisDep, SessionDep, SettingsDep, ViewerUser
from app.models.enums import KnowledgeDocType
from app.schemas.knowledge import (
    IncidentResolutionCreate,
    IncidentResolutionOut,
    KnowledgeDocumentCreate,
    KnowledgeDocumentOut,
)
from app.services import knowledge as knowledge_service

router = APIRouter(tags=["knowledge"])


@router.post(
    "/incidents/{incident_id}/resolution",
    response_model=IncidentResolutionOut,
    status_code=status.HTTP_201_CREATED,
)
async def record_incident_resolution(
    incident_id: uuid.UUID,
    body: IncidentResolutionCreate,
    operator: OperatorUser,
    session: SessionDep,
    redis: RedisDep,
    settings: SettingsDep,
    ip: ClientIp,
) -> IncidentResolutionOut:
    return await knowledge_service.upsert_incident_resolution(
        session, redis, settings, operator, incident_id, body, ip
    )


@router.get("/history/incidents", response_model=list[IncidentResolutionOut])
async def search_historical_incidents(
    user: ViewerUser,
    session: SessionDep,
    settings: SettingsDep,
    q: str | None = Query(default=None, max_length=500),
    limit: Annotated[int, Query(ge=1, le=50)] = 20,
) -> list[IncidentResolutionOut]:
    return await knowledge_service.search_incident_resolutions(
        session, settings, user.organization_id, query=q, limit=limit
    )


@router.get("/knowledge", response_model=list[KnowledgeDocumentOut])
async def list_or_search_knowledge(
    user: ViewerUser,
    session: SessionDep,
    settings: SettingsDep,
    q: str | None = Query(default=None, max_length=500),
    doc_type: KnowledgeDocType | None = None,
    limit: Annotated[int, Query(ge=1, le=50)] = 20,
) -> list[KnowledgeDocumentOut]:
    return await knowledge_service.search_knowledge_documents(
        session,
        settings,
        user.organization_id,
        query=q,
        doc_type=doc_type.value if doc_type else None,
        limit=limit,
    )


@router.post(
    "/knowledge",
    response_model=KnowledgeDocumentOut,
    status_code=status.HTTP_201_CREATED,
)
async def create_knowledge_document(
    body: KnowledgeDocumentCreate,
    operator: OperatorUser,
    session: SessionDep,
    settings: SettingsDep,
    ip: ClientIp,
) -> KnowledgeDocumentOut:
    return await knowledge_service.create_knowledge_document(session, settings, operator, body, ip)


@router.delete("/knowledge/{document_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_knowledge_document(
    document_id: uuid.UUID,
    operator: OperatorUser,
    session: SessionDep,
    ip: ClientIp,
) -> Response:
    await knowledge_service.delete_knowledge_document(session, operator, document_id, ip)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
