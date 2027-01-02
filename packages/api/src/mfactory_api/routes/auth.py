"""``/api/v1/auth``: sign in, sign out, and who is signed in.

The session is a cookie the page cannot read (``HttpOnly``) and the browser sends only from this site
(``SameSite=Strict``). It is ``Secure`` when the page is read over https. On this machine the page is also read over
http, where the browser would not send such a cookie back. A proxy that ends the https says so in ``X-Forwarded-Proto``,
which uvicorn believes only from the addresses in ``FORWARDED_ALLOW_IPS``.
"""

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request, Response, Security, status
from pydantic import BaseModel

from mfactory_api.routes.guards import api_token_scheme, require_write_header, session_cookie, signed_in
from mfactory_core.users import Auth, SignInError, TooManyTriesError, User, UserStoreError


class SignIn(BaseModel):
    username: str
    password: str


def _user(user: User) -> dict[str, Any]:
    return {"username": user.username, "name": user.name, "org_admin": user.org_admin}


def _https(request: Request) -> bool:
    return request.url.scheme == "https"


def auth_router(auth: Auth | None) -> APIRouter:
    router = APIRouter(prefix="/api/v1/auth", tags=["auth"])
    write = [Depends(require_write_header)]

    @router.get("/me", dependencies=[Security(api_token_scheme)])
    def me(request: Request, response: Response) -> dict[str, Any]:
        response.headers["Cache-Control"] = "no-store"
        if auth is None:
            return {"login": False, "user": None}
        return {"login": True, "user": _user(signed_in(auth, request))}

    @router.post("/login", dependencies=write)
    def login(body: SignIn, request: Request, response: Response) -> dict[str, Any]:
        if auth is None:
            raise HTTPException(status.HTTP_409_CONFLICT, "sign-in is off")
        try:
            token, user = auth.sign_in(body.username, body.password)
        except TooManyTriesError as e:
            raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, str(e)) from None
        except SignInError as e:
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, str(e)) from None
        except UserStoreError as e:
            raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, str(e)) from None
        response.set_cookie(
            session_cookie(request),
            token,
            max_age=auth.session_seconds,
            httponly=True,
            samesite="strict",
            secure=_https(request),
        )
        return {"login": True, "user": _user(user)}

    @router.post("/logout", status_code=status.HTTP_204_NO_CONTENT, dependencies=write)
    def logout(request: Request, response: Response) -> None:
        name: str = session_cookie(request)
        token: str | None = request.cookies.get(name)
        if auth is not None and token:
            try:
                auth.sign_out(token)
            except UserStoreError as e:
                raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, str(e)) from None
        response.delete_cookie(name, httponly=True, samesite="strict", secure=_https(request))

    return router
