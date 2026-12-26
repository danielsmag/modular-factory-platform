"""Who calls ``/mcp``: with sign-in on, the user whose API token the request carries."""

from collections.abc import Callable

from anyio import to_thread
from starlette.datastructures import Headers
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from mfactory_core.users import User, UserStoreError


def bearer_token(header: str | None) -> str | None:
    """The token of an ``Authorization: Bearer`` header, which may be empty. None for any other header."""
    scheme, _, token = (header or "").partition(" ")
    return token.strip() if scheme.lower() == "bearer" else None


class TokenRequired:
    """Lets a request through with its user on ``request.state``, else answers 401. A cookie does not count."""

    def __init__(self, app: ASGIApp, user_of: Callable[[str], User | None]) -> None:
        self._app = app
        self._user_of = user_of

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self._app(scope, receive, send)
            return
        token: str | None = bearer_token(Headers(scope=scope).get("authorization"))
        try:
            user: User | None = await to_thread.run_sync(self._user_of, token) if token else None
        except UserStoreError as e:
            await JSONResponse({"detail": str(e)}, 503)(scope, receive, send)
            return
        if user is None:
            told: str = "send an API token, made on the Account page: Authorization: Bearer <token>"
            await JSONResponse({"detail": told}, 401, {"WWW-Authenticate": "Bearer"})(scope, receive, send)
            return
        scope.setdefault("state", {})["user"] = user
        await self._app(scope, receive, send)
