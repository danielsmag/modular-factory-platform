"""Who calls ``/mcp``: with sign-in on, the user whose API token the request carries."""

from collections.abc import Callable

from anyio import to_thread
from fastmcp.server.auth import AccessToken, TokenVerificationError, TokenVerifier
from starlette.middleware import Middleware
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from mfactory_core.users import User, UserStoreError


def bearer_token(header: str | None) -> str | None:
    """The token of an ``Authorization: Bearer`` header, which may be empty. None for any other header."""
    scheme, _, token = (header or "").partition(" ")
    return token.strip() if scheme.lower() == "bearer" else None


class ApiTokens(TokenVerifier):
    """Lets a request through with its user in the access token's claims, else answers 401. A cookie does not
    count."""

    def __init__(self, user_of: Callable[[str], User | None]) -> None:
        super().__init__()
        self._user_of = user_of

    async def verify_token(self, token: str) -> AccessToken | None:
        try:
            user: User | None = await to_thread.run_sync(self._user_of, token)
        except UserStoreError as e:
            raise TokenVerificationError(str(e)) from e
        if user is None:
            return None
        return AccessToken(token=token, client_id=user.username, scopes=[], claims={"user": user})

    def get_middleware(self) -> list[Middleware]:
        return [Middleware(_Unavailable), *super().get_middleware()]


class _Unavailable:
    """Answers 503 when a token cannot be checked, which is not the same as a wrong one."""

    def __init__(self, app: ASGIApp) -> None:
        self._app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        try:
            await self._app(scope, receive, send)
        except TokenVerificationError as e:
            await JSONResponse({"detail": str(e)}, 503)(scope, receive, send)
