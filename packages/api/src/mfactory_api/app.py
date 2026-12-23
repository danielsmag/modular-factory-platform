"""The app, built from the collaborators it is given. It creates none of them."""

from collections.abc import AsyncIterator, Callable, Sequence
from contextlib import AsyncExitStack, asynccontextmanager

from fastapi import APIRouter, Depends, FastAPI
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from starlette.applications import Starlette

from mfactory_api.trace_hub import TraceHub
from mfactory_api.web import WebFiles
from mfactory_core import Settings


def create_app(
    settings: Settings,
    routers: Sequence[APIRouter],
    mcp: Starlette | None = None,
    hub: TraceHub | None = None,
    public: Sequence[APIRouter] = (),
    guard: Callable[..., object] | None = None,
    shared: Sequence[APIRouter] = (),
    admin_to_write: Callable[..., object] | None = None,
) -> FastAPI:
    """Assemble the app from its settings, routers, MCP app and trace hub. The container chooses all of them.

    ``guard`` is a dependency every route of ``routers`` and ``shared`` needs; those of ``public`` are open to
    anyone. A route of ``shared`` needs ``admin_to_write`` too.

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
    for router in public:
        app.include_router(router)
    for router in routers:
        app.include_router(router, dependencies=[Depends(guard)] if guard is not None else [])
    for router in shared:
        app.include_router(router, dependencies=[Depends(d) for d in (guard, admin_to_write) if d is not None])
    if mcp is not None:
        app.router.routes.extend(mcp.routes)
    if settings.web_dir is not None:
        # Mounted last, so every API route above wins over a file of the same path.
        app.mount("/", WebFiles(directory=settings.web_dir, html=True), name="web")
    return app
