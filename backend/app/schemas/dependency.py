import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, model_validator

from app.models.enums import (
    DependencyCriticality,
    DependencyProtocol,
    Environment,
    ServiceStatus,
    Tier,
)


class DependencyCreate(BaseModel):
    source_service_id: uuid.UUID
    target_service_id: uuid.UUID
    protocol: DependencyProtocol = DependencyProtocol.HTTP
    criticality: DependencyCriticality = DependencyCriticality.HARD

    @model_validator(mode="after")
    def validate_not_self(self) -> "DependencyCreate":
        if self.source_service_id == self.target_service_id:
            raise ValueError("a service cannot depend on itself")
        return self


class DependencyOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    source_service_id: uuid.UUID
    target_service_id: uuid.UUID
    protocol: DependencyProtocol
    criticality: DependencyCriticality
    created_at: datetime


class GraphServiceNode(BaseModel):
    id: uuid.UUID
    name: str
    slug: str
    environment: Environment
    tier: Tier
    status: ServiceStatus
    active_incidents: int
    impacted_by_dependency: bool = False
    impact_reason: str | None = None


class BlastRadiusReport(BaseModel):
    root_service_id: uuid.UUID
    root_service_name: str
    root_status: ServiceStatus
    impacted_service_ids: list[uuid.UUID]
    impacted_service_names: list[str]


class DependencyGraphOut(BaseModel):
    nodes: list[GraphServiceNode]
    edges: list[DependencyOut]
    blast_radius: list[BlastRadiusReport]
