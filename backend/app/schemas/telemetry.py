import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from app.models.enums import LogSeverity, TelemetryEventType


class TelemetryEventCreate(BaseModel):
    service_id: uuid.UUID
    event_type: TelemetryEventType = TelemetryEventType.LOG
    severity: LogSeverity = LogSeverity.INFO
    trace_id: str | None = Field(default=None, max_length=64)
    message: str = Field(min_length=1, max_length=8000)
    attributes: dict[str, Any] = Field(default_factory=dict)
    occurred_at: datetime | None = None


class TelemetryEventBatchCreate(BaseModel):
    events: list[TelemetryEventCreate] = Field(min_length=1, max_length=500)


class TelemetryEventOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    service_id: uuid.UUID
    event_type: TelemetryEventType
    severity: LogSeverity
    trace_id: str | None
    message: str
    attributes: dict[str, Any]
    occurred_at: datetime


class MetricCreate(BaseModel):
    service_id: uuid.UUID
    name: str = Field(min_length=1, max_length=100)
    value: float
    labels: dict[str, Any] = Field(default_factory=dict)
    recorded_at: datetime | None = None


class MetricBatchCreate(BaseModel):
    metrics: list[MetricCreate] = Field(min_length=1, max_length=1000)


class MetricOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    service_id: uuid.UUID
    name: str
    value: float
    labels: dict[str, Any]
    recorded_at: datetime


class MetricSummaryOut(BaseModel):
    service_id: uuid.UUID
    name: str
    count: int
    min: float
    max: float
    avg: float
    latest: float


class TraceTimelineOut(BaseModel):
    trace_id: str
    event_count: int
    services_involved: list[uuid.UUID]
    events: list[TelemetryEventOut]
