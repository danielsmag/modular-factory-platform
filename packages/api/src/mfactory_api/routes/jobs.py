"""``/api/v1/jobs``: create a job, read jobs, and report a step's outcome.

A new job runs the project's pipe as it is now, read through the dashboard source, and keeps it: later moves
use the pipe the job started with. Every move goes through ``mfactory_core.jobs.engine``, as the worker's and the
MCP tools' do; ``JobService`` is what they share.

``POST /jobs/{id}/outcome`` both answers a human step and reports any other step's outcome by hand, such as
a ``checks`` step no worker runs yet. It names the step it answers, so an answer sent from a page that is out
of date is refused instead of moving the job twice. ``who`` is shown but not checked here: there is no login yet,
and ``by`` is recorded as given. (A step for the author is also answered by their reply on the issue, where GitHub
says who wrote it: ``mfactory-scheduler``.)

Writes need the header ``X-Requested-By: mfactory`` (see ``guards.py``).
"""

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Response, status
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, Field

from mfactory_api.routes.guards import require_write_header
from mfactory_core.dashboard import ProjectError, ProjectNotFoundError
from mfactory_core.jobs import (
    Job,
    JobError,
    JobNotFoundError,
    JobService,
    JobStoreError,
)
from mfactory_core.pipes.model import PipeError, PipeNotFoundError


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


def refused(error: Exception) -> HTTPException:
    """The status a jobs error means."""
    if isinstance(error, JobStoreError):
        return HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, str(error))
    if isinstance(error, ProjectError) and not isinstance(error, ProjectNotFoundError):
        return HTTPException(status.HTTP_502_BAD_GATEWAY, str(error))
    if isinstance(error, (JobNotFoundError, ProjectNotFoundError, PipeNotFoundError)):
        return HTTPException(status.HTTP_404_NOT_FOUND, str(error))
    return HTTPException(status.HTTP_409_CONFLICT, str(error))  # a stale step, an outcome the step does not take


def jobs_router(jobs: JobService) -> APIRouter:
    router = APIRouter(prefix="/api/v1", tags=["jobs"])
    write = [Depends(require_write_header)]

    def detail(job: Job) -> dict[str, Any]:
        try:
            return jobs.detail(job, jobs.files(job.id))
        except (JobError, PipeError) as e:
            raise refused(e) from None

    @router.post("/jobs", status_code=status.HTTP_201_CREATED, dependencies=write)
    def create_job(body: NewJob) -> dict[str, Any]:
        try:
            return detail(jobs.create(body.project, body.pipe, body.title, body.text))
        except (JobError, ProjectError, PipeNotFoundError) as e:
            raise refused(e) from None

    @router.get("/jobs")
    def list_jobs(
        response: Response, project: str | None = None, status: str | None = None, limit: int = 100
    ) -> dict[str, Any]:
        response.headers["Cache-Control"] = "no-store"
        if jobs.error is not None:
            return {"jobs": [], "error": jobs.error}
        try:
            return {"jobs": [jobs.summary(job) for job in jobs.jobs(project, status, limit)], "error": None}
        except JobStoreError as e:
            return {"jobs": [], "error": str(e)}

    @router.get("/jobs/{job_id}")
    def show_job(job_id: int, response: Response) -> dict[str, Any]:
        response.headers["Cache-Control"] = "no-store"
        try:
            return detail(jobs.get(job_id))
        except JobError as e:
            raise refused(e) from None

    @router.get("/jobs/{job_id}/files/{name}", response_class=PlainTextResponse)
    def read_file(job_id: int, name: str) -> str:
        try:
            jobs.get(job_id)
            return jobs.file(job_id, name).body
        except JobError as e:
            raise refused(e) from None

    @router.post("/jobs/{job_id}/outcome", dependencies=write)
    def report_outcome(job_id: int, body: OutcomeReport) -> dict[str, Any]:
        try:
            return detail(jobs.report(job_id, body.step, body.outcome, body.text, body.by))
        except (JobError, PipeError) as e:
            raise refused(e) from None

    return router
