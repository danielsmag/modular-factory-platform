"""``/api/v1/jobs``: create a job, read jobs, and report a step's outcome.

A new job runs the project's pipe as it is now, read through the dashboard source, and keeps it: later moves
use the pipe the job started with. Every move goes through ``mfactory_core.jobs.engine``, as the worker's and the
MCP tools' do; ``JobService`` is what they share.

``GET /jobs?desk=<id>`` is only the jobs of that job desk's projects (see ``desks.py``), and ``?assignee=me`` only
those who asks holds (assigned to them or a team of theirs, or waiting for one), on every desk or off them. A job
they hold is theirs to see whatever its project, and it alone of that project. Each row names its pipe as it was by
``pipe_digest``, and ``pipes`` gives the steps of each, which is what the desk's view by steps draws its columns
from.

``PUT /jobs/{id}/assignee`` assigns a job to a user or a team, or to nobody. ``PUT /jobs/{id}/waiting`` makes it
wait for one, with a reason, or for another job that who asks sees, and ``POST /jobs/{id}/continue`` ends the wait.
Anyone who sees the job may do all three. A user must see the project or be in a team the job is with; any team may
be named. While a job waits, no worker claims it and no outcome is taken. A wait for a job ends by itself when that
job is ``done``, and needs no sign-in.

``POST /jobs/{id}/outcome`` both answers a human step and reports any other step's outcome by hand, such as
a ``checks`` step no worker runs yet. It names the step it answers, so an answer sent from a page that is out
of date is refused instead of moving the job twice. With sign-in on, a job of a project the user does not see is
not there (404), only those the step's ``who`` names may answer it, and the user is recorded as ``by``. (A step for
the author is also answered by their reply on the issue, where the tracker says who wrote it:
``mfactory-scheduler``.)

``GET /jobs/{id}/runs/{run}/events`` is what an agent did in one try of a step, and ``.../stream`` the same as
server-sent events that go on while the run does (see ``trace_hub.py``). A page that cannot stream asks for the events.

Writes need the header ``X-Requested-By: mfactory`` (see ``guards.py``).
"""

import asyncio
import json
from collections.abc import AsyncIterator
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
    SUB_JOBS,
    Job,
    JobError,
    JobNotFoundError,
    JobService,
    JobStoreError,
    Run,
    TraceEvent,
    job_holder,
    waited_job,
)
from mfactory_core.jobs.model import job_key
from mfactory_core.jobs.proposals import MAX_PROPOSED, MAX_TITLE, Proposal
from mfactory_core.pipes.model import PipeError, PipeNotFoundError
from mfactory_core.users import Desks, Team, User, UserStoreError, Viewer, holder_team, team_holder


class NewJob(BaseModel):
    project: str
    pipe: str | None = None
    """The project's default pipe when not given."""
    title: str = Field(min_length=1)
    text: str = ""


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


class NewSubJob(Assignment):
    """``username`` or ``team`` is who it is assigned to."""

    title: str = Field(min_length=1)
    text: str = ""
    pipe: str | None = None
    """One of the project's pipes. When not given a person answers the job once, and no agent runs."""


class Wait(Assignment):
    job: int | None = None
    """Another job's id, in place of ``username`` and ``team``."""
    reason: str = ""
    """Needed for a user or a team."""


class Continue(BaseModel):
    text: str = ""
    """Saved as ``waiting.md``, which later steps read."""


def refused(error: Exception) -> HTTPException:
    """The status a jobs error means."""
    if isinstance(error, JobStoreError):
        return HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, str(error))
    if isinstance(error, ProjectError) and not isinstance(error, ProjectNotFoundError):
        return HTTPException(status.HTTP_502_BAD_GATEWAY, str(error))
    if isinstance(error, (JobNotFoundError, ProjectNotFoundError, PipeNotFoundError)):
        return HTTPException(status.HTTP_404_NOT_FOUND, str(error))
    return HTTPException(status.HTTP_409_CONFLICT, str(error))  # a stale step, an outcome the step does not take


HEARTBEAT_SECONDS = 15.0
"""How long a stream waits for news before it sends a comment, which keeps the connection from being closed as idle."""
BATCH = 500


def frame(event: str, data: object, event_id: int | None = None) -> str:
    """One server-sent event. ``event_id`` is what a browser sends back as ``Last-Event-ID`` when it reconnects."""
    head: str = "" if event_id is None else f"id: {event_id}\n"
    return f"{head}event: {event}\ndata: {json.dumps(data, separators=(',', ':'))}\n\n"


def _who(job: Job, jobs: JobService) -> list[str]:
    """The names in the ``who`` of the job's step, however the pipe wrote it."""
    step = jobs.pipeline(job).steps.get(job.step)
    who: object = step.options.get("who") if step is not None else None
    found: list[object] = list(who.values()) if isinstance(who, dict) else [who]
    return [name for part in found for name in (part if isinstance(part, list) else [part]) if isinstance(name, str)]


def may_answer(viewer: Viewer, job: Job, jobs: JobService) -> bool:
    if viewer.access is None:
        return True
    author: bool | None = None
    if job.issue is not None:
        mine: str = viewer.accounts.get(job.issue.source, "")
        author = bool(mine) and mine.lower() == job.issue.author.lower()
    return viewer.access.may_answer(
        _who(job, jobs), viewer.team_of(job.project), job.project, author=author, holds=viewer.holds(job)
    )


def jobs_router(
    jobs: JobService, viewers: Viewers, hub: TraceHub | None = None, desks: Desks | None = None
) -> APIRouter:
    router = APIRouter(prefix="/api/v1", tags=["jobs"])
    write = [Depends(require_write_header)]

    def assignable(job: Job) -> list[User]:
        holding: list[str] = [team for holder in (job.assignee, job.waiting_for) if (team := holder_team(holder))]
        try:
            return viewers.assignable(job.project, holding)
        except UserStoreError as e:
            raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, str(e)) from None

    def teams() -> list[Team]:
        try:
            return viewers.assignable_teams()
        except UserStoreError as e:
            raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, str(e)) from None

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

    def holder(job: Job, body: Assignment) -> str:
        """Who the request names, as a job writes it, when the job may be given to them. "" for nobody."""
        username: str = body.username.strip().lower()
        team: str = body.team.strip().lower()
        if username and team:
            raise HTTPException(status.HTTP_409_CONFLICT, "name a user or a team, not both")
        if team:
            if team not in {t.slug for t in teams()}:
                raise HTTPException(status.HTTP_409_CONFLICT, f'there is no team "{team}"')
            return team_holder(team)
        if username and username not in {u.username for u in assignable(job)}:
            raise HTTPException(status.HTTP_409_CONFLICT, f'"{username}" is no active user who sees {job.project}')
        return username

    def signed_in(viewer: Viewer) -> User:
        if viewer.user is None:
            raise HTTPException(status.HTTP_409_CONFLICT, "jobs cannot be assigned: sign-in is off")
        return viewer.user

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

    def may_run_pipe(job: Job, viewer: Viewer) -> bool:
        """It spends tokens and changes the project's repository, so holding the job is not enough."""
        return jobs.can_run_pipe(job) and viewer.sees(job.project) and may_answer(viewer, job, jobs)

    def agreed(job: Job, wanted: list[ProposedJob]) -> list[Proposal]:
        """The proposed sub jobs as the person left them. Raises 409 for a project that was not proposed."""
        projects: set[str] = {each.project for each in jobs.proposed(job)} | {""}
        known: set[str] = {t.slug for t in teams()}
        for each in wanted:
            if each.project not in projects:
                raise HTTPException(status.HTTP_409_CONFLICT, f'no sub job was proposed for "{each.project}"')
            if each.team and each.team not in known:
                raise HTTPException(status.HTTP_409_CONFLICT, f'there is no team "{each.team}"')
        return [Proposal(each.title.strip(), each.text.strip(), each.project, each.team) for each in wanted]

    def detail(job: Job, viewer: Viewer) -> dict[str, Any]:
        people: list[User] = [] if viewer.user is None else assignable(job)
        found: list[Team] = [] if viewer.user is None else teams()
        try:
            names: dict[str, str] = viewers.names()
            found_job: dict[str, Any] = jobs.detail(job, jobs.files(job.id), jobs.runs(job.id))
            return found_job | shown(job, viewer, names) | family(job, viewer, names) | {
                "assignable": [{"username": u.username, "name": u.name} for u in people],
                "assignable_teams": [{"team": t.slug, "name": t.name} for t in found],
                "may_answer": may_answer(viewer, job, jobs),
                "proposed": proposals(job, names),
                "may_run_pipe": may_run_pipe(job, viewer),
            }
        except (JobError, PipeError) as e:
            raise refused(e) from None

    def visible(job_id: int, viewer: Viewer) -> Job:
        """The job, when the viewer sees it. Raises JobNotFoundError or JobStoreError."""
        job: Job = jobs.get(job_id)
        if not viewer.sees_job(job):
            raise JobNotFoundError(f"there is no job {job_key(job_id)}")
        return job

    def on_desk(desk_id: int, viewer: Viewer) -> list[str]:
        """The projects of a desk the user sees, those of them they see."""
        if desks is None or viewer.user is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, f"there is no desk {desk_id}")
        with answered():
            projects = desks.get(viewer.user, desk_id).desk.projects
        return [project for project in projects if viewer.sees(project)]

    @router.post("/jobs", status_code=status.HTTP_201_CREATED, dependencies=write)
    def create_job(body: NewJob, viewer: Viewer = Depends(viewers.of)) -> dict[str, Any]:
        try:
            if not viewer.sees(body.project):
                raise ProjectNotFoundError(f'no project is named "{body.project}"')
            return detail(jobs.create(body.project, body.pipe, body.title, body.text), viewer)
        except (JobError, ProjectError, PipeNotFoundError) as e:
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
        only: list[str] | None = viewer.projects() if desk is None else on_desk(desk, viewer)
        held_by: list[str] | None = None if assignee is None else [assignee]
        if assignee == "me":
            if viewer.user is None:
                raise HTTPException(status.HTTP_409_CONFLICT, "nothing is assigned: sign-in is off")
            held_by = viewer.holders()
        # A job the viewer holds shows with those of the projects they see, but not on a desk of other projects.
        also: list[str] = viewer.holders() if desk is None else []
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

    @router.get("/jobs/{job_id}")
    def show_job(job_id: int, response: Response, viewer: Viewer = Depends(viewers.of)) -> dict[str, Any]:
        response.headers["Cache-Control"] = "no-store"
        try:
            return detail(visible(job_id, viewer), viewer)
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
            visible(job_id, viewer)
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
            await asyncio.to_thread(visible, job_id, viewer)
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
            visible(job_id, viewer)
            return jobs.file(job_id, name).body
        except JobError as e:
            raise refused(e) from None

    @router.put("/jobs/{job_id}/assignee", dependencies=write)
    def assign_job(job_id: int, body: Assignment, viewer: Viewer = Depends(viewers.of)) -> dict[str, Any]:
        signed_in(viewer)
        try:
            job: Job = visible(job_id, viewer)
            return detail(jobs.assign(job_id, holder(job, body)), viewer)
        except (JobError, PipeError) as e:
            raise refused(e) from None

    @router.post("/jobs/{job_id}/sub-jobs", status_code=status.HTTP_201_CREATED, dependencies=write)
    def open_sub_job(job_id: int, body: NewSubJob, viewer: Viewer = Depends(viewers.of)) -> dict[str, Any]:
        """Open a job this one waits for. Answers this one, with the new job in ``sub_jobs``."""
        try:
            job: Job = visible(job_id, viewer)
            if body.username or body.team:
                signed_in(viewer)
            by: str = viewer.user.username if viewer.user else ""
            jobs.open_sub_job(job_id, body.pipe or None, body.title, body.text, holder(job, body), by)
            return detail(jobs.get(job_id), viewer)
        except (JobError, ProjectError, PipeError) as e:
            raise refused(e) from None

    @router.put("/jobs/{job_id}/pipe", dependencies=write)
    def run_pipe(job_id: int, body: PipeChoice, viewer: Viewer = Depends(viewers.of)) -> dict[str, Any]:
        """Let agents do a sub job in place of the person it waits for: it starts over on a pipe of its project."""
        try:
            job: Job = visible(job_id, viewer)
            if jobs.can_run_pipe(job) and not may_run_pipe(job, viewer):
                raise HTTPException(status.HTTP_403_FORBIDDEN, f"you may not start agents in {job.project}")
            user = viewer.user
            by: str | None = f"user:{user.username}" if user else None
            return detail(jobs.run_pipe(job_id, body.pipe or None, by, user.name if user else ""), viewer)
        except (JobError, ProjectError, PipeError) as e:
            raise refused(e) from None

    @router.put("/jobs/{job_id}/waiting", dependencies=write)
    def make_job_wait(job_id: int, body: Wait, viewer: Viewer = Depends(viewers.of)) -> dict[str, Any]:
        try:
            job: Job = visible(job_id, viewer)
            if body.job is None:
                username: str = signed_in(viewer).username
                return detail(jobs.wait(job_id, holder(job, body), body.reason, username), viewer)
            if body.username or body.team:
                raise HTTPException(status.HTTP_409_CONFLICT, "name a user, a team or a job, not several")
            visible(body.job, viewer)  # one who asks does not see is not there to wait for
            by: str = viewer.user.username if viewer.user else ""
            return detail(jobs.wait(job_id, job_holder(body.job), body.reason, by), viewer)
        except (JobError, PipeError) as e:
            raise refused(e) from None

    @router.post("/jobs/{job_id}/continue", dependencies=write)
    def continue_job(job_id: int, body: Continue, viewer: Viewer = Depends(viewers.of)) -> dict[str, Any]:
        try:
            job: Job = visible(job_id, viewer)
            if waited_job(job.waiting_for) is None and job.waiting_for != SUB_JOBS:
                signed_in(viewer)
            text: str = body.text.strip()
            note: str = f"{viewer.user.name}: {text}" if text and viewer.user else text
            return detail(jobs.resume(job_id, note), viewer)
        except (JobError, PipeError) as e:
            raise refused(e) from None

    @router.post("/jobs/{job_id}/outcome", dependencies=write)
    def report_outcome(
        job_id: int, body: OutcomeReport, viewer: Viewer = Depends(viewers.of)
    ) -> dict[str, Any]:
        try:
            job: Job = visible(job_id, viewer)
            # A step the job has left is refused below as stale, whoever it was for.
            if body.step == job.step and not may_answer(viewer, job, jobs):
                raise HTTPException(status.HTTP_403_FORBIDDEN, f"you may not answer the {job.step} step of this job")
            user = viewer.user
            by: str | None = f"user:{user.username}" if user else None
            by_name: str = user.name if user else ""
            chosen: list[Proposal] | None = None if body.sub_jobs is None else agreed(job, body.sub_jobs)
            moved: Job = jobs.report(job_id, body.step, body.outcome, body.text, by, by_name, chosen)
            return detail(moved, viewer)
        except (JobError, PipeError) as e:
            raise refused(e) from None

    return router
