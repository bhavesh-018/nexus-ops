import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import DateTime, ForeignKey, Index, String, Text, func, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, CreatedAt, UUIDPrimaryKey, check_in
from app.models.enums import IncidentEventType, IncidentStatus, Severity


class Incident(UUIDPrimaryKey, Base):
    """Operational incident triggered by a threshold breach or created manually."""

    __tablename__ = "incidents"
    __table_args__ = (
        check_in("severity", Severity, "severity"),
        check_in("status", IncidentStatus, "status"),
    )

    organization_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE")
    )
    service_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("services.id", ondelete="CASCADE"), index=True
    )
    assigned_to: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    title: Mapped[str] = mapped_column(String(300))
    severity: Mapped[str] = mapped_column(String(20))
    status: Mapped[str] = mapped_column(
        String(20), default=IncidentStatus.OPEN.value, server_default="open"
    )
    dedup_key: Mapped[str | None] = mapped_column(String(255))
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


Index(
    "ix_incidents_org_status_started",
    Incident.organization_id,
    Incident.status,
    Incident.started_at.desc(),
)

# At most one active (non-resolved) incident per (org, dedup_key). Once resolved, a future
# recurrence of the same failure can cleanly open a new incident.
Index(
    "uq_incidents_active_dedup_key",
    Incident.organization_id,
    Incident.dedup_key,
    unique=True,
    postgresql_where=text("dedup_key IS NOT NULL AND status != 'resolved'"),
)


class IncidentEvent(UUIDPrimaryKey, CreatedAt, Base):
    """Chronological timeline entry attached to an incident."""

    __tablename__ = "incident_events"
    __table_args__ = (check_in("event_type", IncidentEventType, "event_type"),)

    incident_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("incidents.id", ondelete="CASCADE")
    )
    event_type: Mapped[str] = mapped_column(String(50))
    description: Mapped[str] = mapped_column(Text)
    payload: Mapped[dict[str, Any]] = mapped_column(
        JSONB, default=dict, server_default=text("'{}'::jsonb")
    )


Index("ix_incident_events_incident_created", IncidentEvent.incident_id, IncidentEvent.created_at)
