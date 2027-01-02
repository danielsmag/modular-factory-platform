"""``/api/v1/users``, ``/api/v1/teams`` and ``/api/v1/account``: the platform's people.

Who may do what is ``mfactory_core.users.People``'s to say. These routes need a signed-in user, so with sign-in off
they answer 409. Writes need the header ``X-Requested-By: mfactory`` (see ``guards.py``).
"""

from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel, Field

from mfactory_api.routes.guards import require_write_header, session_cookie
from mfactory_core.users import (
    DEFAULT_TOKEN_DAYS,
    ApiToken,
    NotAllowedError,
    People,
    PeopleError,
    Profile,
    TakenError,
    Team,
    TeamMembers,
    UnknownError,
    User,
    UserChange,
    UserStoreError,
)


class NewUser(BaseModel):
    username: str
    name: str = ""
    password: str
    org_admin: bool = False


class UserEdit(BaseModel):
    name: str | None = None
    org_admin: bool | None = None
    active: bool | None = None
    password: str | None = None
    accounts: dict[str, str] | None = None


class NewTeam(BaseModel):
    slug: str
    name: str = ""


class TeamEdit(BaseModel):
    does: str = Field(max_length=300)
    """What the team does, in a line, for the agents that propose sub jobs."""


class Membership(BaseModel):
    admin: bool = False


class AccountEdit(BaseModel):
    name: str | None = None
    accounts: dict[str, str] = Field(default_factory=dict)


class NewToken(BaseModel):
    name: str
    expires_in_days: int = DEFAULT_TOKEN_DAYS


class NewPassword(BaseModel):
    current: str
    new: str


_STATUS: tuple[tuple[type[Exception], int], ...] = (
    (NotAllowedError, status.HTTP_403_FORBIDDEN),
    (UnknownError, status.HTTP_404_NOT_FOUND),
    (TakenError, status.HTTP_409_CONFLICT),
    (PeopleError, status.HTTP_400_BAD_REQUEST),
    (UserStoreError, status.HTTP_503_SERVICE_UNAVAILABLE),
)


@contextmanager
def answered() -> Iterator[None]:
    """A people error as the status it means."""
    try:
        yield
    except (PeopleError, UserStoreError) as e:
        code: int = next(code for kind, code in _STATUS if isinstance(e, kind))
        raise HTTPException(code, str(e)) from None


def _user(user: User) -> dict[str, Any]:
    return {"username": user.username, "name": user.name, "org_admin": user.org_admin, "active": user.active}


def _profile(profile: Profile) -> dict[str, Any]:
    return _user(profile.user) | {"teams": dict(profile.teams), "accounts": dict(profile.accounts)}


def _token(token: ApiToken) -> dict[str, Any]:
    return {
        "id": token.id,
        "name": token.name,
        "created_at": token.created_at.isoformat(),
        "last_used_at": token.last_used_at.isoformat() if token.last_used_at else None,
        "expires_at": token.expires_at.isoformat() if token.expires_at else None,
    }


def _with_session(request: Request) -> None:
    """A token cannot make or remove tokens: one that leaked would outlive its removal."""
    if request.headers.get("authorization"):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "sign in on the page to manage tokens")


def _team(found: TeamMembers) -> dict[str, Any]:
    members: list[dict[str, Any]] = [
        {"username": m.user.username, "name": m.user.name, "admin": m.admin} for m in found.members
    ]
    team: Team = found.team
    return {"slug": team.slug, "name": team.name, "does": team.does, "manage": found.manage, "members": members}


def people_router(people: People | None) -> APIRouter:
    router = APIRouter(prefix="/api/v1", tags=["people"])
    write = [Depends(require_write_header)]

    def asking(request: Request) -> tuple[People, User]:
        user: User | None = getattr(request.state, "user", None)
        if people is None or user is None:
            raise HTTPException(status.HTTP_409_CONFLICT, "there are no users: sign-in is off")
        return people, user

    @router.get("/users")
    def list_users(response: Response, a: tuple[People, User] = Depends(asking)) -> dict[str, Any]:
        response.headers["Cache-Control"] = "no-store"
        with answered():
            return {"users": [_profile(p) for p in a[0].users(a[1])]}

    @router.post("/users", status_code=status.HTTP_201_CREATED, dependencies=write)
    def add_user(body: NewUser, a: tuple[People, User] = Depends(asking)) -> dict[str, Any]:
        with answered():
            made = a[0].add_user(a[1], body.username, body.name, body.password, org_admin=body.org_admin)
            return _profile(made)

    @router.patch("/users/{username}", dependencies=write)
    def change_user(username: str, body: UserEdit, a: tuple[People, User] = Depends(asking)) -> dict[str, Any]:
        with answered():
            return _profile(a[0].change_user(a[1], username, UserChange(**body.model_dump())))

    @router.get("/teams")
    def list_teams(response: Response, a: tuple[People, User] = Depends(asking)) -> dict[str, Any]:
        response.headers["Cache-Control"] = "no-store"
        with answered():
            return {
                "teams": [_team(t) for t in a[0].teams(a[1])],
                "people": [{"username": u.username, "name": u.name} for u in a[0].directory(a[1])],
            }

    @router.post("/teams", status_code=status.HTTP_201_CREATED, dependencies=write)
    def add_team(body: NewTeam, a: tuple[People, User] = Depends(asking)) -> dict[str, Any]:
        with answered():
            team = a[0].add_team(a[1], body.slug, body.name)
        return {"slug": team.slug, "name": team.name}

    @router.put("/teams/{slug}", status_code=status.HTTP_204_NO_CONTENT, dependencies=write)
    def describe_team(slug: str, body: TeamEdit, a: tuple[People, User] = Depends(asking)) -> None:
        with answered():
            a[0].describe_team(a[1], slug, body.does)

    @router.delete("/teams/{slug}", status_code=status.HTTP_204_NO_CONTENT, dependencies=write)
    def remove_team(slug: str, a: tuple[People, User] = Depends(asking)) -> None:
        with answered():
            a[0].remove_team(a[1], slug)

    @router.put("/teams/{slug}/members/{username}", status_code=status.HTTP_204_NO_CONTENT, dependencies=write)
    def set_member(slug: str, username: str, body: Membership, a: tuple[People, User] = Depends(asking)) -> None:
        with answered():
            a[0].set_member(a[1], slug, username, admin=body.admin)

    @router.delete("/teams/{slug}/members/{username}", status_code=status.HTTP_204_NO_CONTENT, dependencies=write)
    def remove_member(slug: str, username: str, a: tuple[People, User] = Depends(asking)) -> None:
        with answered():
            a[0].remove_member(a[1], slug, username)

    @router.get("/account")
    def account(response: Response, a: tuple[People, User] = Depends(asking)) -> dict[str, Any]:
        response.headers["Cache-Control"] = "no-store"
        with answered():
            return _profile(a[0].profile(a[1]))

    @router.put("/account", dependencies=write)
    def change_account(body: AccountEdit, a: tuple[People, User] = Depends(asking)) -> dict[str, Any]:
        with answered():
            return _profile(a[0].change_account(a[1], body.name, body.accounts))

    @router.get("/account/tokens")
    def list_tokens(response: Response, a: tuple[People, User] = Depends(asking)) -> dict[str, Any]:
        response.headers["Cache-Control"] = "no-store"
        with answered():
            return {"tokens": [_token(t) for t in a[0].tokens(a[1])]}

    session = [*write, Depends(_with_session)]

    @router.post("/account/tokens", status_code=status.HTTP_201_CREATED, dependencies=session)
    def add_token(body: NewToken, response: Response, a: tuple[People, User] = Depends(asking)) -> dict[str, Any]:
        response.headers["Cache-Control"] = "no-store"
        with answered():
            token, secret = a[0].add_token(a[1], body.name, body.expires_in_days)
        return _token(token) | {"token": secret}

    @router.delete("/account/tokens/{token_id}", status_code=status.HTTP_204_NO_CONTENT, dependencies=session)
    def remove_token(token_id: int, a: tuple[People, User] = Depends(asking)) -> None:
        with answered():
            a[0].remove_token(a[1], token_id)

    @router.post("/account/password", status_code=status.HTTP_204_NO_CONTENT, dependencies=write)
    def change_password(body: NewPassword, request: Request, a: tuple[People, User] = Depends(asking)) -> None:
        with answered():
            a[0].change_password(a[1], body.current, body.new, request.cookies.get(session_cookie(request), ""))

    return router
