import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from app.models.enums import IncidentEventType, IncidentStatus, ServiceStatus, Severity


class IncidentCreate(BaseModel):
    service_id: uuid.UUID
    title: str = Field(min_length=3, max_length=300)
    severity: Severity = Severity.WARNING
    description: str | None = Field(default=None, max_length=4000)


class IncidentUpdate(BaseModel):
    status: IncidentStatus | None = None
    severity: Severity | None = None
    assigned_to: uuid.UUID | None = None
    note: str | None = Field(default=None, max_length=4000)


class IncidentNoteCreate(BaseModel):
    description: str = Field(min_length=1, max_length=4000)
    payload: dict[str, Any] = Field(default_factory=dict)


class IncidentEventOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    incident_id: uuid.UUID
    event_type: IncidentEventType
    description: str
    payload: dict[str, Any]
    created_at: datetime


class IncidentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    organization_id: uuid.UUID
    service_id: uuid.UUID
    assigned_to: uuid.UUID | None
    title: str
    severity: Severity
    status: IncidentStatus
    dedup_key: str | None
    started_at: datetime
    resolved_at: datetime | None


class IncidentDetailOut(IncidentOut):
    events: list[IncidentEventOut]


class ServiceHealthOut(BaseModel):
    service_id: uuid.UUID
    status: ServiceStatus
    active_incidents: int
    updated_at: datetime
    cache_hit: bool
