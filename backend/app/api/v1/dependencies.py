"""Service dependency mapping & blast-radius graph REST endpoints."""

import uuid

from fastapi import APIRouter, Response, status

from app.api.deps import ClientIp, OperatorUser, SessionDep, ViewerUser
from app.schemas.dependency import DependencyCreate, DependencyGraphOut, DependencyOut
from app.services import dependencies as dep_service

router = APIRouter(prefix="/dependencies", tags=["dependencies"])


@router.get("/graph", response_model=DependencyGraphOut)
async def get_dependency_graph(
    user: ViewerUser,
    session: SessionDep,
) -> DependencyGraphOut:
    return await dep_service.build_dependency_graph(session, user.organization_id)


@router.post("", response_model=DependencyOut, status_code=status.HTTP_201_CREATED)
async def create_dependency(
    body: DependencyCreate,
    operator: OperatorUser,
    session: SessionDep,
    ip: ClientIp,
) -> DependencyOut:
    dep = await dep_service.create_dependency(session, operator, body, ip)
    return DependencyOut.model_validate(dep)


@router.delete("/{dependency_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_dependency(
    dependency_id: uuid.UUID,
    operator: OperatorUser,
    session: SessionDep,
    ip: ClientIp,
) -> Response:
    await dep_service.delete_dependency(session, operator, dependency_id, ip)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
