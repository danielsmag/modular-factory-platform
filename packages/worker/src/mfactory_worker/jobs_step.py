"""The ``jobs`` step: open its sub jobs, and once they have all ended say PASS or FAIL. No agent runs.

A worker claims the step twice. The first time there are no sub jobs of this visit (``parent_version``): it opens
them, and the job waits. When the last one has ended the wait is over: a worker claims the step again, finds them, and
ends it. With ``choose`` an agent's step has picked which ones (``mfactory_core.jobs.picks``).
"""

from collections.abc import Callable, Collection, Sequence
from dataclasses import dataclass, replace
from datetime import datetime
from typing import Any

from mfactory_core.dashboard import ProjectError
from mfactory_core.errors import FactoryError
from mfactory_core.jobs import Job, JobFile, JobStore, escalate, latest_files, move, start
from mfactory_core.jobs.picks import picked
from mfactory_core.jobs.sub_jobs import ONE_ANSWER
from mfactory_core.pipes.model import PipeError, Pipeline, Step
from mfactory_core.users import UserStoreError, team_holder


class CannotOpenError(FactoryError):
    """The sub jobs cannot be opened yet: the job waits with this as its note."""


@dataclass(frozen=True, slots=True)
class JobsStep:
    pipeline_of: Callable[[str, str], Pipeline]
    """A project's pipe by name, as it is now. Raises ProjectError or PipeError."""
    teams: Callable[[], Collection[str]] | None = None
    """The ids of the teams there are. None with sign-in off: then a team is only a name on the job."""

    def run(self, job: Job, pipeline: Pipeline, jobs: JobStore, worker: str, at: datetime) -> str:
        """Do the step for a claimed job, and return what was done, for the log. Raises CannotOpenError, with nothing
        stored, and JobConflictError when someone moved the job meanwhile."""
        if job.parent_id is not None:
            jobs.save(escalate(job, pipeline, "a sub job cannot open sub jobs", at=at))
            return "escalated"
        mine: list[Job] = [sub for sub in jobs.sub_jobs(job.id) if sub.parent_version == job.version]
        step: Step = pipeline.steps[job.step]
        files: list[JobFile] = latest_files(jobs.files(job.id))
        entries: list[dict[str, Any]] = picked(job, step, files)
        if not entries and not mine:
            jobs.save(move(job, pipeline, "PASS", reason=f"{step.options['choose']} picked no sub job", at=at))
            return "PASS"
        if not mine:
            opened = [self._sub_job(job, entry, files, at) for entry in entries]
            jobs.open_sub_jobs(job, worker, opened, at)
            return f"opened {len(opened)} sub jobs"
        bad: list[Job] = [sub for sub in mine if sub.status != "done"]
        reason: str = ", ".join(f"{sub.key} {sub.title}: {sub.status}" for sub in bad)
        reason = reason or f"{len(mine)} sub job{'s' if len(mine) > 1 else ''} done"
        if left := [entry["title"] for entry in step.options["open"] if entry not in entries]:
            reason += f"; not opened: {', '.join(left)}"
        outcome: str = "FAIL" if bad else "PASS"
        jobs.save(move(job, pipeline, outcome, reason=reason, at=at))
        return outcome

    def _sub_job(
        self, job: Job, entry: dict[str, Any], files: Sequence[JobFile], at: datetime
    ) -> tuple[Job, list[JobFile]]:
        team: str = entry.get("team", "")
        try:
            known: bool = not team or self.teams is None or team in self.teams()
        except UserStoreError as e:
            raise CannotOpenError(f"the teams cannot be read: {e}") from None
        if not known:
            raise CannotOpenError(f'there is no team "{team}" to give "{entry["title"]}" to: add it in Settings')
        pipe: Pipeline = ONE_ANSWER
        if "pipe" in entry:
            try:
                pipe = self.pipeline_of(job.project, entry["pipe"])
            except (ProjectError, PipeError) as e:
                raise CannotOpenError(f'the pipe "{entry["pipe"]}" cannot be read: {e}') from None
        made: Job = start(pipe, project=job.project, title=entry["title"], text=entry.get("text", ""), at=at)
        if not made.open:
            raise CannotOpenError(f'the pipe "{pipe.name}" has no step switched on')
        made = replace(
            made,
            assignee=team_holder(team) if team else "",
            parent_id=job.id,
            holds_parent=True,
            parent_version=job.version,
            priority=job.priority,
            effort=job.effort,
        )
        # With no step, so an agent is given it as data (inputs.py): the parent's request may have shaped it.
        given = [JobFile(file.name, "", file.body, at) for file in files if file.name == entry.get("shows")]
        return made, given
