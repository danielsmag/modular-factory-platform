"""Who may ask: a signed-in user for every route but health and the sign-in itself, and a header for a write.

A write needs the header ``X-Requested-By: mfactory``. A page on another site cannot add a custom
header without the browser asking this server first (CORS), and the server allows no other origin, so
another site cannot make your browser write here. The API also answers only a local ``Host``.
"""

from collections.abc import Callable

from fastapi import HTTPException, Request, Security, status
from fastapi.security import APIKeyHeader, HTTPBearer

from mfactory_core.users import Auth, User, UserStoreError
from mfactory_mcp import bearer_token

WRITE_HEADER = "mfactory"

# These two put an "Authorize" button on the docs page and name both headers in the OpenAPI schema. They only read:
# the functions below decide.
api_token_scheme = HTTPBearer(auto_error=False, scheme_name="API token", description="A token from Settings, Account.")
_write_header = APIKeyHeader(
    name="X-Requested-By",
    auto_error=False,
    scheme_name="Write header",
    description=f"Every write needs it. The value is: {WRITE_HEADER}",
)


def session_cookie(request: Request) -> str:
    """The session cookie's name. It names the port, as browsers share a cookie between a host's ports, and two
    platforms on one machine would sign each other out."""
    return f"mfactory_session_{request.url.port or 80}"


def signed_in(auth: Auth, request: Request) -> User:
    """Who the request's API token, else its cookie, says is asking, or 401."""
    bearer: str | None = bearer_token(request.headers.get("authorization"))
    try:
        user: User | None
        if bearer is not None:  # a token that is wrong does not fall back to the cookie
            user = auth.user_of_token(bearer)
        else:
            token: str | None = request.cookies.get(session_cookie(request))
            user = auth.user_of(token) if token else None
    except UserStoreError as e:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, str(e)) from None
    if user is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "sign in first")
    return user


def require_user(auth: Auth | None) -> Callable[..., None]:
    """The dependency of a route that needs a user. ``auth`` is None when sign-in is off, and then anyone may ask."""

    def check(request: Request, _: object = Security(api_token_scheme)) -> None:
        if auth is not None:
            request.state.user = signed_in(auth, request)

    return check


def require_write_header(x_requested_by: str | None = Security(_write_header)) -> None:
    if x_requested_by != WRITE_HEADER:
        raise HTTPException(status.HTTP_403_FORBIDDEN, f"a write needs the header X-Requested-By: {WRITE_HEADER}")


def require_admin_to_write(request: Request) -> None:
    """For what the whole organization shares, such as connections: everyone reads it, its admin changes it."""
    user: User | None = getattr(request.state, "user", None)
    if user is not None and not user.org_admin and request.method not in ("GET", "HEAD", "OPTIONS"):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "only an admin of the organization may change this")
