"""The versioned API. Only the health check exists so far."""

from fastapi import APIRouter

from mfactory_api.models import HealthResponse


def v1_router(version: str) -> APIRouter:
    """Routes under /api/v1. ``version`` is the running build's, given by the composition root."""
    router = APIRouter(prefix="/api/v1", tags=["v1"])

    @router.get("/health", response_model=HealthResponse)
    def health() -> HealthResponse:
        return HealthResponse(version=version)

    return router
