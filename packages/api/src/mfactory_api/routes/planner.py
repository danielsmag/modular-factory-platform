"""``/api/v1/planner``: ask the planner, and read what it answered.

``POST /planner/messages`` keeps a message and answers at once: the API runs no agents, so a worker answers it
(``mfactory_worker.planner``), and the page asks for the conversation until its last message is ``answered`` or
``failed``. A message's ``calls`` say what the planner has looked at and changed so far.

A conversation is only its owner's: another user's is not there (404). With sign-in off every conversation is shared.

``GET /planner.json`` is what the planner found in the open jobs, which the page polls, and a decision about a finding
is made as the person who sends it.
"""

from dataclasses import asdict
from typing import Any, Final

from fastapi import APIRouter, Depends, HTTPException, Response, status
from pydantic import BaseModel, Field

from mfactory_api.routes.guards import require_write_header
from mfactory_api.routes.jobs import refused
from mfactory_api.viewer import Viewers
from mfactory_core.errors import FactoryError
from mfactory_core.planner import (
    MAX_MESSAGE_CHARS,
    Decision,
    Findings,
    Message,
    PlannerError,
    PlannerNotFoundError,
    PlannerService,
    PlannerStoreError,
    Scans,
    finding_row,
)
from mfactory_core.planner.service import MAX_CONTEXT_CHARS
from mfactory_core.users import Viewer

API: Final = "/api/v1/planner"


class NewMessage(BaseModel):
    question: str = Field(min_length=1, max_length=MAX_MESSAGE_CHARS)
    conversation: int | None = None
    """One of your conversations to go on with. A new one when not given."""
    context: str = Field(default="", max_length=MAX_CONTEXT_CHARS)
    """The page you are on, in words, such as ``job MF-55``: what "this job" means in the question."""


class FindingDecision(BaseModel):
    decision: Decision
    """``hold`` the job until the other is done, ``stop`` it as a duplicate, or ``dismiss`` the finding."""


def _shown(message: Message) -> dict[str, Any]:
    return {
        "id": message.id,
        "conversation": message.conversation,
        "question": message.question,
        "asked_at": message.asked_at.isoformat(),
        "status": message.status,
        "answer": message.answer,
        "error": message.error,
        "calls": [asdict(call) for call in message.calls],
        "model": message.model,
        "tokens": None if message.usage is None else message.usage.total,
        "cost_usd": None if message.cost is None else float(message.cost),
    }


def _refused(error: FactoryError) -> HTTPException:
    """The status an error means, also one of the jobs a finding is about."""
    if not isinstance(error, PlannerError):
        return refused(error)
    if isinstance(error, PlannerStoreError):
        return HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, str(error))
    if isinstance(error, PlannerNotFoundError):
        return HTTPException(status.HTTP_404_NOT_FOUND, str(error))
    return HTTPException(status.HTTP_409_CONFLICT, str(error))


def _username(viewer: Viewer) -> str:
    return viewer.user.username if viewer.user is not None else ""


def planner_router(planner: PlannerService, findings: Findings, scans: Scans | None, viewers: Viewers) -> APIRouter:
    """``scans`` is None without a database."""
    router = APIRouter(tags=["planner"])

    @router.get("/planner.json")
    def found(response: Response, viewer: Viewer = Depends(viewers.of)) -> dict[str, Any]:
        """What the planner found in the jobs you see, the open findings first. ``off`` says why it does not look."""
        response.headers["Cache-Control"] = "no-store"
        body: dict[str, Any] = {"off": planner.error, "findings": [], "open": 0, "scanned_at": None, "error": ""}
        if scans is None or planner.error is not None:
            return body
        if not scans.on:
            body["off"] = "[planner] scan_minutes is 0 in platform.toml"
        try:
            rows = [finding_row(seen) for seen in findings.seen_by(viewer)]
            state = scans.state()
        except FactoryError as e:
            raise _refused(e) from None
        return body | {
            "findings": rows,
            "open": sum(row["status"] == "open" for row in rows),
            "scanned_at": None if state.scanned_at is None else state.scanned_at.isoformat(),
            "error": state.error,
        }

    @router.post(
        f"{API}/findings/{{finding}}/decision",
        status_code=status.HTTP_204_NO_CONTENT,
        dependencies=[Depends(require_write_header)],
    )
    def decide(finding: int, body: FindingDecision, viewer: Viewer = Depends(viewers.of)) -> None:
        """Decide about an open finding. Holding and stopping change its ``job``, as you."""
        try:
            findings.decide(viewer, finding, body.decision)
        except FactoryError as e:
            raise _refused(e) from None

    @router.get(API)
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

    @router.get(f"{API}/conversations/{{conversation}}")
    def read(conversation: int, response: Response, viewer: Viewer = Depends(viewers.of)) -> dict[str, Any]:
        response.headers["Cache-Control"] = "no-store"
        try:
            return {"messages": [_shown(m) for m in planner.conversation(_username(viewer), conversation)]}
        except PlannerError as e:
            raise _refused(e) from None

    @router.post(f"{API}/messages", status_code=status.HTTP_202_ACCEPTED, dependencies=[Depends(require_write_header)])
    def ask(body: NewMessage, viewer: Viewer = Depends(viewers.of)) -> dict[str, Any]:
        try:
            return _shown(planner.ask(_username(viewer), body.question, body.context, body.conversation))
        except PlannerError as e:
            raise _refused(e) from None

    return router
