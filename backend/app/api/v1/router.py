from fastapi import APIRouter

from app.api.v1 import (
    assistant,
    audit_logs,
    auth,
    dependencies,
    incidents,
    knowledge,
    services,
    telemetry,
    users,
)

api_router = APIRouter(prefix="/api/v1")
api_router.include_router(auth.router)
api_router.include_router(users.router)
api_router.include_router(services.router)
api_router.include_router(audit_logs.router)
api_router.include_router(telemetry.router)
api_router.include_router(incidents.router)
api_router.include_router(assistant.router)
api_router.include_router(dependencies.router)
api_router.include_router(knowledge.router)
