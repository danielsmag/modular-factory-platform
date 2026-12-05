"""The app, built from the collaborators it is given. It creates none of them."""

from collections.abc import Sequence

from fastapi import APIRouter, FastAPI
from fastapi.middleware.trustedhost import TrustedHostMiddleware

from mfactory_api.web import WebFiles
from mfactory_core import Settings


def create_app(settings: Settings, routers: Sequence[APIRouter]) -> FastAPI:
    """Assemble the app from its settings and routers. The container chooses both."""
    app = FastAPI(title="modular-factory platform API", docs_url="/api/v1/docs", openapi_url="/api/v1/openapi.json")
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=list(settings.allowed_hosts))
    for router in routers:
        app.include_router(router)
    if settings.web_dir is not None:
        # Mounted last, so every API route above wins over a file of the same path.
        app.mount("/", WebFiles(directory=settings.web_dir, html=True), name="web")
    return app
