"""``/api/v1/desks``: the job desks the signed-in user is on or manages.

Who may do what is ``mfactory_core.users.Desks``'s to say. These routes need a signed-in user, so with sign-in off
they answer 409. Writes need the header ``X-Requested-By: mfactory`` (see ``guards.py``).
"""

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel

from mfactory_api.routes.guards import require_write_header
from mfactory_api.routes.people import answered
from mfactory_core.users import Desk, DeskChoices, DeskContent, Desks, User


class DeskBody(BaseModel):
    name: str
    projects: list[str] = []
    teams: list[str] = []
    users: list[str] = []

    def content(self) -> DeskContent:
        return DeskContent(self.name, tuple(self.projects), tuple(self.teams), tuple(self.users))


def _desk(desk: Desk, *, manage: bool) -> dict[str, Any]:
    return {
        "id": desk.id,
        "name": desk.name,
        "projects": list(desk.projects),
        "teams": list(desk.teams),
        "users": list(desk.users),
        "manage": manage,
    }


def _choices(choices: DeskChoices) -> dict[str, Any]:
    return {
        "projects": list(choices.projects),
        "teams": [{"slug": t.slug, "name": t.name} for t in choices.teams],
        "people": [{"username": u.username, "name": u.name} for u in choices.people],
    }


def desks_router(desks: Desks | None) -> APIRouter:
    router = APIRouter(prefix="/api/v1", tags=["desks"])
    write = [Depends(require_write_header)]

    def asking(request: Request) -> tuple[Desks, User]:
        user: User | None = getattr(request.state, "user", None)
        if desks is None or user is None:
            raise HTTPException(status.HTTP_409_CONFLICT, "there are no desks: sign-in is off")
        return desks, user

    @router.get("/desks")
    def list_desks(response: Response, a: tuple[Desks, User] = Depends(asking)) -> dict[str, Any]:
        response.headers["Cache-Control"] = "no-store"
        with answered():
            return {
                "desks": [_desk(seen.desk, manage=seen.manage) for seen in a[0].seen_by(a[1])],
                "create": a[0].creates(a[1]),
                "choices": _choices(a[0].choices(a[1])),
            }

    @router.post("/desks", status_code=status.HTTP_201_CREATED, dependencies=write)
    def add_desk(body: DeskBody, a: tuple[Desks, User] = Depends(asking)) -> dict[str, Any]:
        with answered():
            return _desk(a[0].create(a[1], body.content()), manage=True)

    @router.put("/desks/{desk_id}", dependencies=write)
    def change_desk(desk_id: int, body: DeskBody, a: tuple[Desks, User] = Depends(asking)) -> dict[str, Any]:
        with answered():
            return _desk(a[0].update(a[1], desk_id, body.content()), manage=True)

    @router.delete("/desks/{desk_id}", status_code=status.HTTP_204_NO_CONTENT, dependencies=write)
    def remove_desk(desk_id: int, a: tuple[Desks, User] = Depends(asking)) -> None:
        with answered():
            a[0].remove(a[1], desk_id)

    return router
