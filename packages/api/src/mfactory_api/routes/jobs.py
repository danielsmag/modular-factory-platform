"""``/api/v1/jobs``: create a job, read jobs, and report a step's outcome.

A new job runs the project's pipe as it is now, read through the dashboard source, and keeps it: later moves
use the pipe the job started with. Every move goes through ``mfactory_core.jobs.engine``, as the worker's do.

``POST /jobs/{id}/outcome`` both answers a human step and reports any other step's outcome by hand, such as
a ``checks`` step no worker runs yet. It names the step it answers, so an answer sent from a page that is out
of date is refused instead of moving the job twice. ``who`` is shown but not checked: there is no login yet,
and ``by`` is recorded as given.

Writes need the header ``X-Requested-By: mfactory`` (see ``guards.py``).
"""

from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Response, status
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, Field

from mfactory_api.routes.guards import require_write_header
from mfactory_core import DashboardSource
from mfactory_core.dashboard import ProjectError, ProjectNotFoundError
from mfactory_core.jobs import (
    Job,
    JobConflictError,
    JobFile,
    JobStore,
    JobStoreError,
    JobStoreState,
    OutcomeError,
    latest_files,
    move,
    outcomes,
    start,
)
from mfactory_core.jobs.store import history_to_json
from mfactory_core.pipes import Pipeline, PipeNotFoundError
from mfactory_core.pipes.model import PipeError
from mfactory_core.pipes.resolve import pipeline_from_declaration


class NewJob(BaseModel):
    project: str
    pipe: str | None = None
    """The project's default pipe when not given."""
    title: str = Field(min_length=1)
    text: str = ""


class OutcomeReport(BaseModel):
    step: str
    """The step the outcome is for. It must still be the job's step."""
    outcome: str
    text: str = ""
    """Saved as ``<step>.md``, which later steps read."""
    by: str | None = None


def pinned_pipeline(job: Job) -> Pipeline:
    """The pipe the job started with."""
    return pipeline_from_declaration(job.pipe, job.pipe_declaration, f"job {job.id}")


def job_summary(job: Job) -> dict[str, Any]:
    """What a table of jobs shows of one job."""
    return {
        "id": job.id,
        "project": job.project,
        "pipe": job.pipe,
        "title": job.title,
        "status": job.status,
        "step": job.step,
        "step_type": job.step_type,
        "note": job.note,
        "attempts": job.attempts,
        "created_at": job.created_at.isoformat(),
        "finished_at": job.finished_at.isoformat() if job.finished_at else None,
    }


def job_json(job: Job, pipeline: Pipeline, files: list[JobFile]) -> dict[str, Any]:
    """One job in full: its history, its files, and what its step takes now."""
    options: dict[str, Any] = dict(pipeline.steps[job.step].options) if job.step in pipeline.steps else {}
    return job_summary(job) | {
        "text": job.text,
        "pipe_digest": job.pipe_digest,
        "version": job.version,
        "taken": dict(job.taken),
        "history": history_to_json(job.history),
        "outcomes": outcomes(job, pipeline),
        "who": options.get("who"),
        "ask": options.get("ask"),
        "shows": options.get("shows"),
        "files": [{"name": f.name, "step": f.step, "at": f.at.isoformat()} for f in latest_files(files)],
    }


def jobs_router(source: DashboardSource, state: JobStoreState) -> APIRouter:
    router = APIRouter(prefix="/api/v1", tags=["jobs"])
    write = [Depends(require_write_header)]

    def store() -> JobStore:
        if state.store is None:
            raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, state.error or "the database is not set up")
        return state.store

    def found(job_id: int) -> Job:
        try:
            job: Job | None = store().get(job_id)
        except JobStoreError as e:
            raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, str(e)) from None
        if job is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, f"there is no job {job_id}")
        return job

    def files_of(job_id: int) -> list[JobFile]:
        try:
            return store().files(job_id)
        except JobStoreError as e:
            raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, str(e)) from None

    @router.post("/jobs", status_code=status.HTTP_201_CREATED, dependencies=write)
    def create_job(body: NewJob) -> dict[str, Any]:
        jobs: JobStore = store()
        try:
            pipeline: Pipeline = source.pipeline(body.project, body.pipe)
        except (ProjectNotFoundError, PipeNotFoundError) as e:
            raise HTTPException(status.HTTP_404_NOT_FOUND, str(e)) from None
        except ProjectError as e:
            raise HTTPException(status.HTTP_502_BAD_GATEWAY, str(e)) from None
        job: Job = start(pipeline, project=body.project, title=body.title.strip(), text=body.text)
        try:
            job = jobs.create(job)
        except JobStoreError as e:
            raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, str(e)) from None
        return job_json(job, pipeline, [])

    @router.get("/jobs")
    def list_jobs(
        response: Response, project: str | None = None, status: str | None = None, limit: int = 100
    ) -> dict[str, Any]:
        response.headers["Cache-Control"] = "no-store"
        if state.store is None:
            return {"jobs": [], "error": state.error}
        try:
            return {"jobs": [job_summary(job) for job in state.store.jobs(project, status, limit)], "error": None}
        except JobStoreError as e:
            return {"jobs": [], "error": str(e)}

    @router.get("/jobs/{job_id}")
    def show_job(job_id: int, response: Response) -> dict[str, Any]:
        response.headers["Cache-Control"] = "no-store"
        job: Job = found(job_id)
        return job_json(job, pinned_pipeline(job), files_of(job_id))

    @router.get("/jobs/{job_id}/files/{name}", response_class=PlainTextResponse)
    def read_file(job_id: int, name: str) -> str:
        found(job_id)
        for file in reversed(files_of(job_id)):
            if file.name == name:
                return file.body
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"job {job_id} has no file {name}")

    @router.post("/jobs/{job_id}/outcome", dependencies=write)
    def report_outcome(job_id: int, body: OutcomeReport) -> dict[str, Any]:
        job: Job = found(job_id)
        if body.step != job.step:
            raise HTTPException(status.HTTP_409_CONFLICT, f"job {job_id} has moved on: it is at {job.step} now")
        try:
            pipeline: Pipeline = pinned_pipeline(job)
            moved: Job = move(job, pipeline, body.outcome.strip(), by=(body.by or "").strip() or None)
        except (OutcomeError, PipeError) as e:
            raise HTTPException(status.HTTP_409_CONFLICT, str(e)) from None
        text: str = body.text.strip()
        written: list[JobFile] = [JobFile(f"{job.step}.md", job.step, text, datetime.now(UTC))] if text else []
        try:
            saved: Job = store().save(moved, written)
        except JobConflictError as e:
            raise HTTPException(status.HTTP_409_CONFLICT, str(e)) from None
        except JobStoreError as e:
            raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, str(e)) from None
        return job_json(saved, pipeline, files_of(job_id))

    return router
