import uuid

from sqlalchemy import CheckConstraint, ForeignKey, Index, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, CreatedAt, UUIDPrimaryKey, check_in
from app.models.enums import DependencyCriticality, DependencyProtocol


class ServiceDependency(UUIDPrimaryKey, CreatedAt, Base):
    """Directed edge: `source_service_id` depends on `target_service_id`."""

    __tablename__ = "service_dependencies"
    __table_args__ = (
        check_in("protocol", DependencyProtocol, "protocol"),
        check_in("criticality", DependencyCriticality, "criticality"),
        CheckConstraint("source_service_id != target_service_id", name="no_self_dependency"),
        UniqueConstraint("source_service_id", "target_service_id", name="uq_service_dep_edge"),
    )

    source_service_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("services.id", ondelete="CASCADE"), index=True
    )
    target_service_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("services.id", ondelete="CASCADE"), index=True
    )
    protocol: Mapped[str] = mapped_column(
        String(20), default=DependencyProtocol.HTTP.value, server_default="http"
    )
    criticality: Mapped[str] = mapped_column(
        String(20), default=DependencyCriticality.HARD.value, server_default="hard"
    )


Index(
    "ix_service_dependencies_source_target",
    ServiceDependency.source_service_id,
    ServiceDependency.target_service_id,
)
