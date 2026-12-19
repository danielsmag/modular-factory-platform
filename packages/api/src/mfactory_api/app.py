"""The app, built from the collaborators it is given. It creates none of them."""

from collections.abc import AsyncIterator, Sequence
from contextlib import AsyncExitStack, asynccontextmanager

from fastapi import APIRouter, FastAPI
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from starlette.applications import Starlette

from mfactory_api.trace_hub import TraceHub
from mfactory_api.web import WebFiles
from mfactory_core import Settings


def create_app(
    settings: Settings, routers: Sequence[APIRouter], mcp: Starlette | None = None, hub: TraceHub | None = None
) -> FastAPI:
    """Assemble the app from its settings, routers, MCP app and trace hub. The container chooses all four.

    The MCP app's route (``/mcp``) joins the API's own routes rather than a mount, which would answer
    ``/mcp`` with a redirect to ``/mcp/``. The app's lifespan runs the MCP session manager and the hub.
    """

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        async with AsyncExitStack() as stack:
            if mcp is not None:
                await stack.enter_async_context(mcp.router.lifespan_context(app))
            if hub is not None:
                await stack.enter_async_context(hub)
            yield

    app = FastAPI(
        title="mfactory platform API",
        docs_url="/api/v1/docs",
        openapi_url="/api/v1/openapi.json",
        lifespan=lifespan,
    )
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=list(settings.allowed_hosts))
    for router in routers:
        app.include_router(router)
    if mcp is not None:
        app.router.routes.extend(mcp.routes)
    if settings.web_dir is not None:
        # Mounted last, so every API route above wins over a file of the same path.
        app.mount("/", WebFiles(directory=settings.web_dir, html=True), name="web")
    return app
