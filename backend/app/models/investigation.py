import uuid
from typing import Any

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, CreatedAt, UUIDPrimaryKey


class InvestigationReport(UUIDPrimaryKey, CreatedAt, Base):
    """Structured, evidence-grounded root-cause report produced by the LangGraph AI agent."""

    __tablename__ = "investigation_reports"
    __table_args__ = (
        CheckConstraint(
            "confidence_score >= 0.0 AND confidence_score <= 1.0",
            name="confidence_score_range",
        ),
    )

    incident_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("incidents.id", ondelete="CASCADE")
    )
    summary: Mapped[str] = mapped_column(Text)
    affected_services: Mapped[list[Any]] = mapped_column(
        JSONB, default=list, server_default=text("'[]'::jsonb")
    )
    timeline: Mapped[list[Any]] = mapped_column(
        JSONB, default=list, server_default=text("'[]'::jsonb")
    )
    probable_root_cause: Mapped[str] = mapped_column(Text)
    supporting_evidence: Mapped[list[Any]] = mapped_column(
        JSONB, default=list, server_default=text("'[]'::jsonb")
    )
    confidence_score: Mapped[float] = mapped_column(Float)
    recommended_actions: Mapped[list[Any]] = mapped_column(
        JSONB, default=list, server_default=text("'[]'::jsonb")
    )
    evidence_verified: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default=text("false")
    )
    tool_calls_count: Mapped[int] = mapped_column(
        Integer, default=0, server_default=text("0")
    )
    reflection_retries: Mapped[int] = mapped_column(
        Integer, default=0, server_default=text("0")
    )
    llm_provider: Mapped[str] = mapped_column(String(80))


Index(
    "ix_investigation_reports_incident_created",
    InvestigationReport.incident_id,
    InvestigationReport.created_at.desc(),
)
