import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class EvidenceItem(BaseModel):
    observation_id: str
    tool: str
    finding: str
    details: dict[str, Any] = Field(default_factory=dict)


class InvestigationTimelineItem(BaseModel):
    timestamp: str
    source: str
    summary: str


class RecommendedActionItem(BaseModel):
    title: str
    reason: str
    risk_level: str = "low"
    requires_approval: bool = True


class InvestigationReportOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    incident_id: uuid.UUID
    summary: str
    affected_services: list[str]
    timeline: list[dict[str, Any]]
    probable_root_cause: str
    supporting_evidence: list[dict[str, Any]]
    confidence_score: float = Field(ge=0.0, le=1.0)
    recommended_actions: list[dict[str, Any]]
    evidence_verified: bool
    tool_calls_count: int
    reflection_retries: int
    llm_provider: str
    created_at: datetime


class AssistantAskRequest(BaseModel):
    question: str = Field(min_length=3, max_length=2000)
    service_id: uuid.UUID | None = None
    incident_id: uuid.UUID | None = None


class AssistantCitation(BaseModel):
    tool: str
    summary: str
    details: dict[str, Any] = Field(default_factory=dict)


class AssistantAskResponse(BaseModel):
    question: str
    answer: str
    evidence_backed: bool
    citations: list[AssistantCitation]
    suggested_followups: list[str]
    llm_provider: str
