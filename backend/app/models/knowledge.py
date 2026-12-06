import uuid
from typing import Any

from pgvector.sqlalchemy import Vector
from sqlalchemy import ForeignKey, Index, String, Text, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, CreatedAt, UUIDPrimaryKey, check_in
from app.models.enums import KnowledgeDocType

EMBEDDING_DIM = 384


class IncidentResolution(UUIDPrimaryKey, CreatedAt, Base):
    """Confirmed root-cause & resolution knowledge embedded into pgvector for historical RAG."""

    __tablename__ = "incident_resolutions"

    incident_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("incidents.id", ondelete="CASCADE"), unique=True
    )
    root_cause_confirmed: Mapped[str] = mapped_column(Text)
    resolution_summary: Mapped[str] = mapped_column(Text)
    steps_taken: Mapped[list[Any]] = mapped_column(
        JSONB, default=list, server_default=text("'[]'::jsonb")
    )
    embedding: Mapped[list[float]] = mapped_column(Vector(EMBEDDING_DIM))


Index(
    "ix_incident_resolutions_embedding_hnsw",
    IncidentResolution.embedding,
    postgresql_using="hnsw",
    postgresql_ops={"embedding": "vector_cosine_ops"},
)


class KnowledgeDocument(UUIDPrimaryKey, CreatedAt, Base):
    """Tenant-scoped runbooks, architecture docs, and postmortems embedded in pgvector."""

    __tablename__ = "knowledge_documents"
    __table_args__ = (check_in("doc_type", KnowledgeDocType, "doc_type"),)

    organization_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE"), index=True
    )
    title: Mapped[str] = mapped_column(String(250))
    doc_type: Mapped[str] = mapped_column(
        String(30), default=KnowledgeDocType.RUNBOOK.value, server_default="runbook"
    )
    content: Mapped[str] = mapped_column(Text)
    doc_metadata: Mapped[dict[str, Any]] = mapped_column(
        "metadata", JSONB, default=dict, server_default=text("'{}'::jsonb")
    )
    embedding: Mapped[list[float]] = mapped_column(Vector(EMBEDDING_DIM))


Index(
    "ix_knowledge_documents_embedding_hnsw",
    KnowledgeDocument.embedding,
    postgresql_using="hnsw",
    postgresql_ops={"embedding": "vector_cosine_ops"},
)
