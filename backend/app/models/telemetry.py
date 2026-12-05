import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import BigInteger, DateTime, Float, ForeignKey, Index, String, Text, func, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, UUIDPrimaryKey, check_in
from app.models.enums import LogSeverity, TelemetryEventType


class TelemetryEvent(UUIDPrimaryKey, Base):
    """Normalized log, trace span, or alert event emitted by a monitored service."""

    __tablename__ = "telemetry_events"
    __table_args__ = (
        check_in("event_type", TelemetryEventType, "event_type"),
        check_in("severity", LogSeverity, "severity"),
    )

    service_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("services.id", ondelete="CASCADE")
    )
    event_type: Mapped[str] = mapped_column(String(20))
    severity: Mapped[str] = mapped_column(String(20))
    trace_id: Mapped[str | None] = mapped_column(String(64))
    message: Mapped[str] = mapped_column(Text)
    attributes: Mapped[dict[str, Any]] = mapped_column(
        JSONB, default=dict, server_default=text("'{}'::jsonb")
    )
    occurred_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


Index(
    "ix_telemetry_events_service_occurred",
    TelemetryEvent.service_id,
    TelemetryEvent.occurred_at.desc(),
)
Index("ix_telemetry_events_trace_id", TelemetryEvent.trace_id)


class Metric(Base):
    """Time-series numeric measurement for a monitored service."""

    __tablename__ = "metrics"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    service_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("services.id", ondelete="CASCADE")
    )
    name: Mapped[str] = mapped_column(String(100))
    value: Mapped[float] = mapped_column(Float)
    labels: Mapped[dict[str, Any]] = mapped_column(
        JSONB, default=dict, server_default=text("'{}'::jsonb")
    )
    recorded_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


Index(
    "ix_metrics_service_name_recorded",
    Metric.service_id,
    Metric.name,
    Metric.recorded_at.desc(),
)
