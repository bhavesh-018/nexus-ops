"""AI Investigation report retrieval and AI Operations Assistant Q&A endpoints."""

import uuid

from fastapi import APIRouter

from app.api.deps import RedisDep, SessionDep, SettingsDep, ViewerUser
from app.schemas.investigation import (
    AssistantAskRequest,
    AssistantAskResponse,
    InvestigationReportOut,
)
from app.services import assistant as assistant_service
from app.services import investigations as investigation_service

router = APIRouter(tags=["ai"])


@router.get("/investigations/{report_id}", response_model=InvestigationReportOut)
async def get_investigation_report(
    report_id: uuid.UUID,
    user: ViewerUser,
    session: SessionDep,
) -> InvestigationReportOut:
    report = await investigation_service.get_investigation_report(
        session, user.organization_id, report_id
    )
    return InvestigationReportOut.model_validate(report)


@router.post("/assistant/ask", response_model=AssistantAskResponse)
async def ask_assistant(
    body: AssistantAskRequest,
    user: ViewerUser,
    session: SessionDep,
    redis: RedisDep,
    settings: SettingsDep,
) -> AssistantAskResponse:
    return await assistant_service.ask_operations_assistant(
        session,
        redis,
        settings,
        organization_id=user.organization_id,
        request=body,
    )
