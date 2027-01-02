"""``/api/v1/jobs``: create a job, read jobs, and report a step's outcome.

A new job runs the project's pipe as it is now, read through the dashboard source, and keeps it: later moves
use the pipe the job started with. Every move goes through ``mfactory_core.jobs.engine``, as the worker's and the
MCP tools' do; ``JobService`` is what they share. Who may make a change is ``JobActions``' to say, which also logs it.

``GET /jobs?desk=<id>`` is only the jobs of that job desk's projects (see ``desks.py``), with those of any project that
are with a team of the desk, for who is in that team. ``?assignee=me`` is only those who asks holds (assigned to them
or a team of theirs, or waiting for one), on every desk or off them. A job they hold is theirs to see whatever its
project, and it alone of that project. Each row names its pipe as it was by ``pipe_digest``, and ``pipes`` gives the
steps of each, which is what the desk's view by steps draws its columns from.

``PUT /jobs/{id}/assignee`` assigns a job to a user or a team, or to nobody. ``PUT /jobs/{id}/waiting`` makes it
wait for one, with a reason, or for another job that who asks sees, and ``POST /jobs/{id}/continue`` ends the wait.
Anyone who sees the job may do all three. A user must see the project or be in a team the job is with; any team may
be named. While a job waits, no worker claims it and no outcome is taken. A wait for a job ends by itself when that
job is ``done``, and needs no sign-in.

``PUT /jobs/{id}/priority`` says how urgent an open job is, which anyone who sees it may do, also with sign-in off.
Workers take the most urgent job first. A sub job opened with no priority has its parent's.
``PUT /jobs/{id}/effort`` says how hard its agents think, by the same rules. The next run of an agent uses it.

``POST /jobs/{id}/stop`` ends a job as ``rejected`` at any step, with a reason or the job it duplicates. Who may answer
a maintainer's step of the job may stop it.

``POST /jobs/{id}/outcome`` both answers a human step and reports any other step's outcome by hand, such as
a ``checks`` step no worker runs yet. It names the step it answers, so an answer sent from a page that is out
of date is refused instead of moving the job twice. With sign-in on, a job of a project the user does not see is
not there (404), only those the step's ``who`` names may answer it, and the user is recorded as ``by``. (A step for
the author is also answered by their reply on the issue, where the tracker says who wrote it:
``mfactory-scheduler``.)

``GET /jobs/{id}/runs/{run}/events`` is what an agent did in one try of a step, and ``.../stream`` the same as
server-sent events that go on while the run does (see ``trace_hub.py``). A page that cannot stream asks for the events.

``GET /alerts`` is what waits for who asks, of every job they see: each open job that needs something of them, with
``need`` saying what (``JobActions.need``). The home page shows it on top.

Writes need the header ``X-Requested-By: mfactory`` (see ``guards.py``).
"""

import asyncio
import json
from collections.abc import AsyncIterator, Callable
from typing import Any

from fastapi import APIRouter, Depends, Header, HTTPException, Response, status
from fastapi.responses import PlainTextResponse, StreamingResponse
from pydantic import BaseModel, Field

from mfactory_api.routes.guards import require_write_header
from mfactory_api.routes.people import answered
from mfactory_api.trace_hub import TraceHub
from mfactory_api.viewer import Viewers
from mfactory_core.dashboard import ProjectError, ProjectNotFoundError
from mfactory_core.jobs import (
    PRIORITIES,
    SUB_JOBS,
    Effort,
    Job,
    JobActions,
    JobError,
    JobNotAllowedError,
    JobNotFoundError,
    JobService,
    JobStoreError,
    Priority,
    Run,
    TraceEvent,
    Via,
    waited_job,
)
from mfactory_core.jobs.proposals import MAX_PROPOSED, MAX_TITLE, Proposal
from mfactory_core.pipes.model import PipeError, PipeNotFoundError
from mfactory_core.users import Desk, Desks, Team, User, UserStoreError, Viewer, team_holder


class NewJob(BaseModel):
    project: str
    pipe: str | None = None
    """The project's default pipe when not given."""
    title: str = Field(min_length=1)
    text: str = ""
    priority: Priority = "normal"
    effort: Effort = "default"


class ProposedJob(BaseModel):
    title: str = Field(min_length=1, max_length=MAX_TITLE)
    text: str = ""
    project: str = ""
    """The other project it is for. This job's own when not given."""
    team: str = ""
    """A team's id. The team that owns ``project`` when not given."""


class OutcomeReport(BaseModel):
    step: str
    """The step the outcome is for. It must still be the job's step."""
    outcome: str
    text: str = ""
    """Saved as ``<step>.md``, which later steps read."""
    sub_jobs: list[ProposedJob] | None = Field(default=None, max_length=MAX_PROPOSED)
    """With an approval: the proposed sub jobs to open, as the person left them. All as proposed when not given."""


class PipeChoice(BaseModel):
    pipe: str | None = None
    """One of the project's pipes; its default one when not given."""


class Assignment(BaseModel):
    username: str = ""
    """With no ``team`` either, "" is nobody."""
    team: str = ""
    """A team's id, in place of ``username``."""


class Urgency(BaseModel):
    priority: Priority


class Thinking(BaseModel):
    effort: Effort


class NewSubJob(Assignment):
    """``username`` or ``team`` is who it is assigned to."""

    title: str = Field(min_length=1)
    text: str = ""
    pipe: str | None = None
    """One of the project's pipes. When not given a person answers the job once, and no agent runs."""
    priority: Priority | None = None
    """The priority of the job that opens it when not given."""
    effort: Effort | None = None
    """As for ``priority``."""


class Wait(Assignment):
    job: int | None = None
    """Another job's id, in place of ``username`` and ``team``."""
    reason: str = ""
    """Needed for a user or a team."""


class Stop(BaseModel):
    reason: str = ""
    """Needed without ``duplicate_of``. The job's history keeps it, and the comment on its issue says it."""
    duplicate_of: int | None = None
    """The id of the job that does the same work."""


class Continue(BaseModel):
    text: str = ""
    """Saved as ``waiting.md``, which later steps read."""


REFUSED = (JobError, ProjectError, PipeError, UserStoreError)
"""What a read or a change of a job raises when it cannot be done."""


def refused(error: Exception) -> HTTPException:
    """The status a jobs error means."""
    if isinstance(error, JobNotAllowedError):
        return HTTPException(status.HTTP_403_FORBIDDEN, str(error))
    if isinstance(error, (JobStoreError, UserStoreError)):
        return HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, str(error))
    if isinstance(error, ProjectError) and not isinstance(error, ProjectNotFoundError):
        return HTTPException(status.HTTP_502_BAD_GATEWAY, str(error))
    if isinstance(error, (JobNotFoundError, ProjectNotFoundError, PipeNotFoundError)):
        return HTTPException(status.HTTP_404_NOT_FOUND, str(error))
    return HTTPException(status.HTTP_409_CONFLICT, str(error))  # a stale step, an outcome the step does not take


HEARTBEAT_SECONDS = 15.0
"""How long a stream waits for news before it sends a comment, which keeps the connection from being closed as idle."""
BATCH = 500
MAX_OPEN = 500
"""The most open jobs of one status that are looked through for alerts."""


def frame(event: str, data: object, event_id: int | None = None) -> str:
    """One server-sent event. ``event_id`` is what a browser sends back as ``Last-Event-ID`` when it reconnects."""
    head: str = "" if event_id is None else f"id: {event_id}\n"
    return f"{head}event: {event}\ndata: {json.dumps(data, separators=(',', ':'))}\n\n"


def jobs_router(
    jobs: JobService,
    viewers: Viewers,
    actions: Callable[[Viewer, Via], JobActions],
    hub: TraceHub | None = None,
    desks: Desks | None = None,
) -> APIRouter:
    """``actions`` gives what a viewer may change: every write goes through it."""
    router = APIRouter(prefix="/api/v1", tags=["jobs"])
    write = [Depends(require_write_header)]

    def as_viewer(viewer: Viewer) -> JobActions:
        return actions(viewer, "page")

    def shown(job: Job, viewer: Viewer, names: dict[str, str]) -> dict[str, Any]:
        """The names beside the ids of who holds a job, and the job it waits for."""
        waiting_name: str = names.get(job.waiting_for, job.waiting_for)
        waiting_job: int | None = None
        waiting_status: str | None = None
        target: int | None = waited_job(job.waiting_for)
        if target is not None:
            other: Job = jobs.get(target)
            waiting_status = other.status
            if viewer.sees_job(other):
                waiting_name, waiting_job = f"{other.key} ({other.project})", other.id
            else:
                waiting_name = "another job"
        elif job.waiting_for == SUB_JOBS:
            held: list[Job] = [s for s in jobs.sub_jobs(job.id) if s.holds_parent and s.status != "done"]
            waiting_name = ", ".join(
                f"{sub.key} {sub.title}"
                + (f" ({sub.project})" if sub.project != job.project else "")
                + ("" if sub.open else f" ({sub.status})")
                for sub in held
            )
        return {
            "team": viewer.team_of(job.project),
            "assignee_name": names.get(job.assignee, job.assignee),
            "waiting_name": waiting_name,
            "waiting_job": waiting_job,
            "waiting_status": waiting_status,
            "waiting_by_name": names.get(job.waiting_by, job.waiting_by),
            "mine": viewer.holds(job),
        }

    def family(job: Job, viewer: Viewer, names: dict[str, str]) -> dict[str, Any]:
        """The job this one is part of, and its own sub jobs. Who sees the job reads its parent's request, and how its
        sub jobs stand, but gets an ``id`` to open only for one they see."""
        parent: Job | None = jobs.parent(job)
        return {
            "parent": None
            if parent is None
            else {
                "id": parent.id if viewer.sees_job(parent) else None,
                "project": parent.project,
                "key": parent.key,
                "number": parent.number,
                "title": parent.title,
                "text": parent.text,
            },
            "sub_jobs": [
                {
                    "id": sub.id if viewer.sees_job(sub) else None,
                    "project": sub.project,
                    "key": sub.key,
                    "number": sub.number,
                    "title": sub.title,
                    "status": sub.status,
                    "assignee_name": names.get(sub.assignee, sub.assignee),
                    "finished_at": sub.finished_at.isoformat() if sub.finished_at else None,
                }
                for sub in jobs.sub_jobs(job.id)
            ],
        }

    def proposals(job: Job, names: dict[str, str]) -> list[dict[str, Any]]:
        """What the approval of the job's step would open, each with who would get it."""
        owners: dict[str, str] = viewers.project_teams()
        found: list[dict[str, Any]] = []
        for each in jobs.proposed(job):
            team: str = each.team or owners.get(each.project, "")
            found.append(
                {"title": each.title, "text": each.text, "project": each.project, "team": team,
                 "team_name": names.get(team_holder(team), team) if team else ""}
            )
        return found

    def detail(job: Job, viewer: Viewer) -> dict[str, Any]:
        asker: JobActions = as_viewer(viewer)
        try:
            people: list[User] = [] if viewer.user is None else asker.assignable(job)
            found: list[Team] = [] if viewer.user is None else asker.teams()
            names: dict[str, str] = viewers.names()
            found_job: dict[str, Any] = jobs.detail(job, jobs.files(job.id), jobs.runs(job.id))
            return found_job | shown(job, viewer, names) | family(job, viewer, names) | {
                "assignable": [{"username": u.username, "name": u.name} for u in people],
                "assignable_teams": [{"team": t.slug, "name": t.name} for t in found],
                "may_answer": asker.may_answer(job),
                "may_stop": asker.may_stop(job),
                "proposed": proposals(job, names),
                "may_run_pipe": asker.may_run_pipe(job),
            }
        except REFUSED as e:
            raise refused(e) from None

    def on_desk(desk_id: int, viewer: Viewer) -> tuple[list[str], list[str]]:
        """Whose jobs a desk the user sees shows them: its projects, and its teams as holders of a job."""
        if desks is None or viewer.user is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, f"there is no desk {desk_id}")
        with answered():
            desk: Desk = desks.get(viewer.user, desk_id).desk
        return [project for project in desk.projects if viewer.sees(project)], viewer.holders_on(desk.teams)

    @router.post("/jobs", status_code=status.HTTP_201_CREATED, dependencies=write)
    def create_job(body: NewJob, viewer: Viewer = Depends(viewers.of)) -> dict[str, Any]:
        try:
            made: Job = as_viewer(viewer).create(
                body.project, body.pipe, body.title, body.text, body.priority, body.effort
            )
            return detail(made, viewer)
        except REFUSED as e:
            raise refused(e) from None

    @router.get("/jobs")
    def list_jobs(
        response: Response,
        project: str | None = None,
        status: str | None = None,
        limit: int = 100,
        desk: int | None = None,
        assignee: str | None = None,
        viewer: Viewer = Depends(viewers.of),
    ) -> dict[str, Any]:
        response.headers["Cache-Control"] = "no-store"
        # A job the viewer holds shows with those of the projects they see. On a desk, only one that is with its teams.
        only, also = (viewer.projects(), viewer.holders()) if desk is None else on_desk(desk, viewer)
        held_by: list[str] | None = None if assignee is None else [assignee]
        if assignee == "me":
            if viewer.user is None:
                raise HTTPException(status.HTTP_409_CONFLICT, "nothing is assigned: sign-in is off")
            held_by = viewer.holders()
        if jobs.error is not None:
            return {"jobs": [], "pipes": {}, "error": jobs.error}
        try:
            found: list[Job] = jobs.jobs(project, status, limit, only, held_by, also)
            names: dict[str, str] = viewers.names()
            rows: list[dict[str, Any]] = [
                jobs.summary(job) | shown(job, viewer, names) | {"pipe_digest": job.pipe_digest} for job in found
            ]
            pipes: dict[str, list[str]] = {job.pipe_digest: jobs.steps(job) for job in found}
            return {"jobs": rows, "pipes": pipes, "error": None}
        except JobStoreError as e:
            return {"jobs": [], "pipes": {}, "error": str(e)}

    @router.get("/alerts")
    def alerts(response: Response, viewer: Viewer = Depends(viewers.of)) -> dict[str, Any]:
        """The open jobs that need something of you: the most urgent first, and of those the newest."""
        response.headers["Cache-Control"] = "no-store"
        if jobs.error is not None:
            return {"jobs": [], "error": jobs.error}
        asker: JobActions = as_viewer(viewer)
        try:
            names: dict[str, str] = viewers.names()
            open_jobs: list[Job] = [
                job
                for state in ("running", "waiting")
                for job in jobs.jobs(None, state, MAX_OPEN, viewer.projects(), None, viewer.holders())
            ]
            needs = [(job, need) for job in open_jobs if (need := asker.need(job)) is not None]
            needs.sort(key=lambda each: (PRIORITIES.index(each[0].priority), -each[0].id))
            rows = [jobs.summary(job) | shown(job, viewer, names) | {"need": need} for job, need in needs]
        except REFUSED as e:
            raise refused(e) from None
        return {"jobs": rows, "error": None}

    @router.get("/jobs/{job_id}")
    def show_job(job_id: int, response: Response, viewer: Viewer = Depends(viewers.of)) -> dict[str, Any]:
        response.headers["Cache-Control"] = "no-store"
        try:
            return detail(as_viewer(viewer).visible(job_id), viewer)
        except JobError as e:
            raise refused(e) from None

    @router.get("/jobs/{job_id}/runs/{run_id}/events")
    def run_events(
        job_id: int,
        run_id: int,
        response: Response,
        after: int = 0,
        limit: int = BATCH,
        viewer: Viewer = Depends(viewers.of),
    ) -> dict[str, Any]:
        response.headers["Cache-Control"] = "no-store"
        try:
            as_viewer(viewer).visible(job_id)
            run: Run = jobs.run(job_id, run_id)
            events: list[TraceEvent] = jobs.events(run_id, after, min(max(limit, 1), BATCH))
        except JobError as e:
            raise refused(e) from None
        return {
            "run": jobs.run_json(run),
            "events": [jobs.event_json(event) for event in events],
            "cursor": events[-1].rev if events else after,
        }

    @router.get("/jobs/{job_id}/runs/{run_id}/stream")
    async def run_stream(
        job_id: int,
        run_id: int,
        after: int = 0,
        last_event_id: str | None = Header(default=None),
        viewer: Viewer = Depends(viewers.of),
    ) -> StreamingResponse:
        if hub is None or not hub.ready:
            raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "the trace cannot be streamed: ask for its events")
        cursor: int = int(last_event_id) if last_event_id and last_event_id.isdigit() else after

        def read(since: int) -> tuple[Run, list[TraceEvent]]:
            run: Run = jobs.run(job_id, run_id)  # before its events: a run that has ended has written them all
            return run, jobs.events(run_id, since, BATCH)

        try:
            await asyncio.to_thread(as_viewer(viewer).visible, job_id)
            run, events = await asyncio.to_thread(read, cursor)
        except JobError as e:
            raise refused(e) from None

        async def stream() -> AsyncIterator[str]:
            nonlocal run, events, cursor
            shown: dict[str, Any] | None = None
            with hub.watch(run_id) as woken:
                while True:
                    for event in events:
                        yield frame("event", jobs.event_json(event), event.rev)
                        cursor = event.rev
                    now: dict[str, Any] = jobs.run_json(run)
                    if now != shown:  # its status, or the tokens and cost that grow while it runs
                        shown = now
                        yield frame("run", now)
                    if run.status != "running" and len(events) < BATCH:
                        yield frame("end", {"status": run.status})
                        return
                    if len(events) < BATCH:
                        try:
                            await asyncio.wait_for(woken.get(), HEARTBEAT_SECONDS)
                        except TimeoutError:
                            yield ": keep-alive\n\n"
                    try:
                        run, events = await asyncio.to_thread(read, cursor)
                    except JobError as e:
                        yield frame("failed", {"message": str(e)})
                        return

        return StreamingResponse(
            stream(),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"},
        )

    @router.get("/jobs/{job_id}/files/{name}", response_class=PlainTextResponse)
    def read_file(job_id: int, name: str, viewer: Viewer = Depends(viewers.of)) -> str:
        try:
            as_viewer(viewer).visible(job_id)
            return jobs.file(job_id, name).body
        except JobError as e:
            raise refused(e) from None

    @router.put("/jobs/{job_id}/assignee", dependencies=write)
    def assign_job(job_id: int, body: Assignment, viewer: Viewer = Depends(viewers.of)) -> dict[str, Any]:
        try:
            return detail(as_viewer(viewer).assign(job_id, body.username, body.team), viewer)
        except REFUSED as e:
            raise refused(e) from None

    @router.put("/jobs/{job_id}/priority", dependencies=write)
    def set_priority(job_id: int, body: Urgency, viewer: Viewer = Depends(viewers.of)) -> dict[str, Any]:
        try:
            return detail(as_viewer(viewer).prioritize(job_id, body.priority), viewer)
        except REFUSED as e:
            raise refused(e) from None

    @router.put("/jobs/{job_id}/effort", dependencies=write)
    def set_effort(job_id: int, body: Thinking, viewer: Viewer = Depends(viewers.of)) -> dict[str, Any]:
        try:
            return detail(as_viewer(viewer).set_effort(job_id, body.effort), viewer)
        except REFUSED as e:
            raise refused(e) from None

    @router.post("/jobs/{job_id}/sub-jobs", status_code=status.HTTP_201_CREATED, dependencies=write)
    def open_sub_job(job_id: int, body: NewSubJob, viewer: Viewer = Depends(viewers.of)) -> dict[str, Any]:
        """Open a job this one waits for. Answers this one, with the new job in ``sub_jobs``."""
        try:
            as_viewer(viewer).open_sub_job(
                job_id,
                body.pipe or None,
                body.title,
                body.text,
                body.username,
                body.team,
                body.priority,
                body.effort,
            )
            return detail(jobs.get(job_id), viewer)
        except REFUSED as e:
            raise refused(e) from None

    @router.put("/jobs/{job_id}/pipe", dependencies=write)
    def run_pipe(job_id: int, body: PipeChoice, viewer: Viewer = Depends(viewers.of)) -> dict[str, Any]:
        """Let agents do a sub job in place of the person it waits for: it starts over on a pipe of its project."""
        try:
            return detail(as_viewer(viewer).run_pipe(job_id, body.pipe or None), viewer)
        except REFUSED as e:
            raise refused(e) from None

    @router.put("/jobs/{job_id}/waiting", dependencies=write)
    def make_job_wait(job_id: int, body: Wait, viewer: Viewer = Depends(viewers.of)) -> dict[str, Any]:
        try:
            paused: Job = as_viewer(viewer).wait(
                job_id, username=body.username, team=body.team, job=body.job, reason=body.reason
            )
            return detail(paused, viewer)
        except REFUSED as e:
            raise refused(e) from None

    @router.post("/jobs/{job_id}/continue", dependencies=write)
    def continue_job(job_id: int, body: Continue, viewer: Viewer = Depends(viewers.of)) -> dict[str, Any]:
        try:
            return detail(as_viewer(viewer).resume(job_id, body.text), viewer)
        except REFUSED as e:
            raise refused(e) from None

    @router.post("/jobs/{job_id}/outcome", dependencies=write)
    def report_outcome(
        job_id: int, body: OutcomeReport, viewer: Viewer = Depends(viewers.of)
    ) -> dict[str, Any]:
        chosen: list[Proposal] | None = None
        if body.sub_jobs is not None:
            chosen = [Proposal(s.title.strip(), s.text.strip(), s.project, s.team) for s in body.sub_jobs]
        try:
            return detail(as_viewer(viewer).report(job_id, body.step, body.outcome, body.text, chosen), viewer)
        except REFUSED as e:
            raise refused(e) from None

    @router.post("/jobs/{job_id}/stop", dependencies=write)
    def stop_job(job_id: int, body: Stop, viewer: Viewer = Depends(viewers.of)) -> dict[str, Any]:
        """End the job as ``rejected``, at whatever step it is in."""
        try:
            return detail(as_viewer(viewer).stop(job_id, body.reason, body.duplicate_of), viewer)
        except REFUSED as e:
            raise refused(e) from None

    return router
