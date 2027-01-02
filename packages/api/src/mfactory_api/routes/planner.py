"""``/api/v1/planner``: ask the planner, and read what it answered.

``POST /planner/messages`` keeps a message and answers at once: the API runs no agents, so a worker answers it
(``mfactory_worker.planner``), and the page asks for the conversation until its last message is ``answered`` or
``failed``. A message's ``calls`` say what the planner has looked at so far.

A conversation is only its owner's: another user's is not there (404). With sign-in off every conversation is shared.
"""

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Response, status
from pydantic import BaseModel, Field

from mfactory_api.routes.guards import require_write_header
from mfactory_api.viewer import Viewers
from mfactory_core.planner import (
    MAX_MESSAGE_CHARS,
    Message,
    PlannerError,
    PlannerNotFoundError,
    PlannerService,
    PlannerStoreError,
)
from mfactory_core.planner.service import MAX_CONTEXT_CHARS
from mfactory_core.users import Viewer


class NewMessage(BaseModel):
    question: str = Field(min_length=1, max_length=MAX_MESSAGE_CHARS)
    conversation: int | None = None
    """One of your conversations to go on with. A new one when not given."""
    context: str = Field(default="", max_length=MAX_CONTEXT_CHARS)
    """The page you are on, in words, such as ``job MF-55``: what "this job" means in the question."""


def _shown(message: Message) -> dict[str, Any]:
    return {
        "id": message.id,
        "conversation": message.conversation,
        "question": message.question,
        "asked_at": message.asked_at.isoformat(),
        "status": message.status,
        "answer": message.answer,
        "error": message.error,
        "calls": [{"tool": call.tool, "args": call.args, "status": call.status} for call in message.calls],
        "model": message.model,
        "tokens": None if message.usage is None else message.usage.total,
        "cost_usd": None if message.cost is None else float(message.cost),
    }


def _refused(error: PlannerError) -> HTTPException:
    if isinstance(error, PlannerStoreError):
        return HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, str(error))
    if isinstance(error, PlannerNotFoundError):
        return HTTPException(status.HTTP_404_NOT_FOUND, str(error))
    return HTTPException(status.HTTP_409_CONFLICT, str(error))


def _username(viewer: Viewer) -> str:
    return viewer.user.username if viewer.user is not None else ""


def planner_router(planner: PlannerService, viewers: Viewers) -> APIRouter:
    router = APIRouter(prefix="/api/v1/planner", tags=["planner"])

    @router.get("")
    def conversations(response: Response, viewer: Viewer = Depends(viewers.of)) -> dict[str, Any]:
        """Your conversations, the last asked first. ``error`` says why the planner cannot be asked, when it cannot."""
        response.headers["Cache-Control"] = "no-store"
        if planner.error is not None:
            return {"error": planner.error, "conversations": []}
        try:
            found = planner.conversations(_username(viewer))
        except PlannerError as e:
            raise _refused(e) from None
        return {"error": None, "conversations": [{"id": c.id, "title": c.title, "at": c.at.isoformat()} for c in found]}

    @router.get("/conversations/{conversation}")
    def read(conversation: int, response: Response, viewer: Viewer = Depends(viewers.of)) -> dict[str, Any]:
        response.headers["Cache-Control"] = "no-store"
        try:
            return {"messages": [_shown(m) for m in planner.conversation(_username(viewer), conversation)]}
        except PlannerError as e:
            raise _refused(e) from None

    @router.post("/messages", status_code=status.HTTP_202_ACCEPTED, dependencies=[Depends(require_write_header)])
    def ask(body: NewMessage, viewer: Viewer = Depends(viewers.of)) -> dict[str, Any]:
        try:
            return _shown(planner.ask(_username(viewer), body.question, body.context, body.conversation))
        except PlannerError as e:
            raise _refused(e) from None

    return router
