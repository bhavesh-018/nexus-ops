import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from app.models.enums import KnowledgeDocType


class IncidentResolutionCreate(BaseModel):
    root_cause_confirmed: str = Field(min_length=5, max_length=4000)
    resolution_summary: str = Field(min_length=5, max_length=4000)
    steps_taken: list[str] = Field(default_factory=list)


class IncidentResolutionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    incident_id: uuid.UUID
    incident_title: str | None = None
    service_id: uuid.UUID | None = None
    service_name: str | None = None
    severity: str | None = None
    root_cause_confirmed: str
    resolution_summary: str
    steps_taken: list[str]
    similarity_score: float | None = None
    created_at: datetime


class KnowledgeDocumentCreate(BaseModel):
    title: str = Field(min_length=3, max_length=250)
    doc_type: KnowledgeDocType = KnowledgeDocType.RUNBOOK
    content: str = Field(min_length=10, max_length=20_000)
    metadata: dict[str, Any] = Field(default_factory=dict)


class KnowledgeDocumentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    organization_id: uuid.UUID
    title: str
    doc_type: KnowledgeDocType
    content: str
    metadata: dict[str, Any]
    similarity_score: float | None = None
    created_at: datetime
