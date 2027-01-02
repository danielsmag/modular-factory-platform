"""What one person may do to jobs, whichever way in they use: the page's routes, the MCP tools or the planner.

Every change a person makes goes through ``JobActions``, so the ways in cannot differ in who may do what, and each
change is written to the log (``activity.py``). ``JobService`` under it knows jobs and not people: the worker and the
scheduler, which act for nobody, call that.
"""

import logging
from collections.abc import Sequence
from typing import Literal

from mfactory_core.dashboard import ProjectNotFoundError
from mfactory_core.jobs.activity import Action, ActivityError, Via
from mfactory_core.jobs.model import (
    CI_NOTE,
    REMOTE_NOTE,
    RETRY_NOTE,
    SUB_JOBS,
    Effort,
    Job,
    JobError,
    JobNotAllowedError,
    JobNotFoundError,
    Priority,
    job_holder,
    job_key,
    waited_job,
)
from mfactory_core.jobs.proposals import Proposal
from mfactory_core.jobs.service import JobService
from mfactory_core.pipes.model import PipeError
from mfactory_core.users import People, Team, User, Viewer, holder_team, team_holder

log = logging.getLogger("mfactory.jobs")

type Need = Literal["wait", "answer", "stuck"]
"""What a job needs of someone: it ``wait``s for them, its step takes their ``answer``, or it is ``stuck`` and goes on
only when they do something about the cause."""


class JobActions:
    """The changes ``viewer`` may make. Each raises JobNotFoundError for a job they do not see, JobNotAllowedError for
    one they may not change so, UserStoreError, and what ``JobService`` raises."""

    def __init__(
        self, jobs: JobService, people: People | None, viewer: Viewer, via: Via, planner_message: int | None = None
    ) -> None:
        """``people`` is None with sign-in off, and then a job can be given to nobody. ``planner_message`` is the
        message that asked for the changes, when ``via`` is the planner."""
        self._jobs = jobs
        self._people = people
        self._viewer = viewer
        self._via: Via = via
        self._planner_message = planner_message

    # ---- what the viewer may do ----

    def visible(self, job_id: int) -> Job:
        """The job, when the viewer sees it."""
        job: Job = self._jobs.get(job_id)
        if not self._viewer.sees_job(job):
            raise JobNotFoundError(f"there is no job {job_key(job_id)}")
        return job

    def assignable(self, job: Job) -> list[User]:
        """The users the job may be given to. Empty with sign-in off."""
        if self._people is None:
            return []
        holding: list[str] = [team for holder in (job.assignee, job.waiting_for) if (team := holder_team(holder))]
        return self._people.who_sees(self._viewer.team_of(job.project), job.project, holding)

    def teams(self) -> list[Team]:
        """The teams a job may be given to: any. Empty with sign-in off."""
        return [] if self._people is None else self._people.all_teams()

    def may_answer(self, job: Job) -> bool:
        """Whether the viewer may end the job's step."""
        return self._may(job, self._who(job))

    def may_run_pipe(self, job: Job) -> bool:
        """It spends tokens and changes the project's repository, so holding the job is not enough."""
        return self._jobs.can_run_pipe(job) and self._viewer.sees(job.project) and self.may_answer(job)

    def may_stop(self, job: Job) -> bool:
        """Who may answer a maintainer's step of the job may stop it, whatever its step is."""
        return job.open and self._may(job, [])

    def need(self, job: Job) -> Need | None:
        """What the viewer has to do for the job to go on. None when it moves by itself, or is another's to see to.

        A job with nobody is everybody's who sees it, and one assigned to someone else is theirs.
        """
        if not job.open or not self._viewer.sees_job(job):
            return None
        holders: list[str] = self._viewer.holders()
        if job.waiting_for in holders:
            return "wait"
        if job.assignee and self._viewer.access is not None and job.assignee not in holders:
            return None
        if job.waiting_for:
            return "stuck" if self._waits_in_vain(job) else None
        if job.status == "waiting":
            try:
                return "answer" if self.may_answer(job) else None
            except PipeError:  # one job whose pipe no longer builds must not hide what the others need
                return None
        itself: bool = job.note.startswith((REMOTE_NOTE, CI_NOTE)) or job.note.endswith(RETRY_NOTE)
        return "stuck" if job.note and not itself else None

    def _waits_in_vain(self, job: Job) -> bool:
        """Whether a job it waits for has ended without being done, so that the wait does not end by itself."""
        target: int | None = waited_job(job.waiting_for)
        if target is not None:
            waited: list[Job] = [self._jobs.get(target)]
        elif job.waiting_for == SUB_JOBS:
            waited = [sub for sub in self._jobs.sub_jobs(job.id) if sub.holds_parent]
        else:
            return False
        return any(not other.open and other.status != "done" for other in waited)

    def _may(self, job: Job, who: list[str]) -> bool:
        viewer: Viewer = self._viewer
        if viewer.access is None:
            return True
        author: bool | None = None
        if job.issue is not None:
            mine: str = viewer.accounts.get(job.issue.source, "")
            author = bool(mine) and mine.lower() == job.issue.author.lower()
        return viewer.access.may_answer(
            who, viewer.team_of(job.project), job.project, author=author, holds=viewer.holds(job)
        )

    def _who(self, job: Job) -> list[str]:
        """The names in the ``who`` of the job's step, however the pipe wrote it."""
        step = self._jobs.pipeline(job).steps.get(job.step)
        who: object = step.options.get("who") if step is not None else None
        found: list[object] = list(who.values()) if isinstance(who, dict) else [who]
        return [
            name for part in found for name in (part if isinstance(part, list) else [part]) if isinstance(name, str)
        ]

    # ---- the changes ----

    def create(
        self,
        project: str,
        pipe: str | None,
        title: str,
        text: str,
        priority: Priority = "normal",
        effort: Effort = "default",
    ) -> Job:
        if not self._viewer.sees(project):
            raise ProjectNotFoundError(f'no project is named "{project}"')
        if not title.strip():
            raise JobError("a job needs a title")
        made: Job = self._jobs.create(project, pipe, title, text, priority, effort)
        self._record(
            made.id,
            "create",
            project=project,
            pipe=made.pipe,
            title=made.title,
            priority=made.priority,
            effort=made.effort,
        )
        return made

    def assign(self, job_id: int, username: str = "", team: str = "") -> Job:
        """Assign the job to a user or a team, or with neither to nobody."""
        self._signed_in()
        holder: str = self._holder(self.visible(job_id), username, team)
        assigned: Job = self._jobs.assign(job_id, holder)
        self._record(job_id, "assign", assignee=holder)
        return assigned

    def prioritize(self, job_id: int, priority: Priority) -> Job:
        """Say how urgent the job is. Anyone who sees it may."""
        was: Priority = self.visible(job_id).priority
        changed: Job = self._jobs.prioritize(job_id, priority)
        self._record(job_id, "priority", priority=priority, was=was)
        return changed

    def set_effort(self, job_id: int, effort: Effort) -> Job:
        """Say how hard the job's agents think. Anyone who sees it may."""
        was: Effort = self.visible(job_id).effort
        changed: Job = self._jobs.set_effort(job_id, effort)
        self._record(job_id, "effort", effort=effort, was=was)
        return changed

    def wait(
        self, job_id: int, *, username: str = "", team: str = "", job: int | None = None, reason: str = ""
    ) -> Job:
        """Make the job wait for a user, a team or another job."""
        waiting: Job = self.visible(job_id)
        holder: str
        if job is None:
            self._signed_in()
            holder = self._holder(waiting, username, team)
        elif username or team:
            raise JobError("name a user, a team or a job, not several")
        else:
            self.visible(job)  # one who asks does not see is not there to wait for
            holder = job_holder(job)
        paused: Job = self._jobs.wait(job_id, holder, reason, self._username)
        self._record(job_id, "wait", waiting_for=holder, reason=paused.waiting_reason)
        return paused

    def resume(self, job_id: int, text: str = "") -> Job:
        """End the job's wait, with a note for its later steps."""
        job: Job = self.visible(job_id)
        if waited_job(job.waiting_for) is None and job.waiting_for != SUB_JOBS:
            self._signed_in()
        body: str = text.strip()
        user: User | None = self._viewer.user
        resumed: Job = self._jobs.resume(job_id, f"{user.name}: {body}" if body and user else body)
        self._record(job_id, "continue", waited_for=job.waiting_for, text=body)
        return resumed

    def open_sub_job(
        self,
        job_id: int,
        pipe: str | None,
        title: str,
        text: str,
        username: str = "",
        team: str = "",
        priority: Priority | None = None,
        effort: Effort | None = None,
    ) -> Job:
        """Open a job this one waits for, with this one's priority and effort when none is given. Returns the new
        job."""
        parent: Job = self.visible(job_id)
        if username or team:
            self._signed_in()
        holder: str = self._holder(parent, username, team)
        opened: Job = self._jobs.open_sub_job(job_id, pipe, title, text, holder, self._username, priority, effort)
        self._record(
            job_id,
            "sub_job",
            job=opened.key,
            title=opened.title,
            pipe=opened.pipe,
            assignee=holder,
            priority=opened.priority,
            effort=opened.effort,
        )
        return opened

    def run_pipe(self, job_id: int, pipe: str | None) -> Job:
        """Let agents do a sub job in place of the person it waits for."""
        job: Job = self.visible(job_id)
        if self._jobs.can_run_pipe(job) and not self.may_run_pipe(job):
            raise JobNotAllowedError(f"you may not start agents in {job.project}")
        started: Job = self._jobs.run_pipe(job_id, pipe, self._by, self._name)
        self._record(job_id, "pipe", pipe=started.pipe)
        return started

    def report(
        self, job_id: int, step: str, outcome: str, text: str = "", sub_jobs: Sequence[Proposal] | None = None
    ) -> Job:
        """End the job's step with an outcome. ``sub_jobs`` are the proposed ones as the person left them."""
        job: Job = self.visible(job_id)
        # A step the job has left is refused by the service as stale, whoever it was for.
        if step == job.step and not self.may_answer(job):
            raise JobNotAllowedError(f"you may not answer the {job.step} step of this job")
        if sub_jobs is not None:
            self._check_agreed(job, sub_jobs)
        moved: Job = self._jobs.report(job_id, step, outcome, text, self._by, self._name, sub_jobs)
        self._record(job_id, "outcome", step=step, outcome=outcome.strip(), to=moved.step)
        return moved

    def stop(self, job_id: int, reason: str = "", duplicate_of: int | None = None) -> Job:
        """End the job as ``rejected``, at whatever step it is in. It needs a ``reason``, or the job it duplicates."""
        job: Job = self.visible(job_id)
        if job.open and not self.may_stop(job):
            raise JobNotAllowedError(f"you may not stop the jobs of {job.project}")
        why: str = reason.strip()
        if duplicate_of is not None:
            if duplicate_of == job_id:
                raise JobError(f"job {job.key} is no duplicate of itself")
            other: Job = self.visible(duplicate_of)
            why = f"duplicate of {other.key}" + (f": {why}" if why else "")
        stopped: Job = self._jobs.stop(job_id, why, self._by, self._name)
        self._record(job_id, "stop", step=job.step, reason=why)
        return stopped

    def turn_down(self, job_id: int, kind: str, other_id: int) -> None:
        """Say that what the planner found about the two jobs is not so. Nothing changes but the log."""
        self.visible(job_id)
        self._record(job_id, "turn_down", kind=kind, other=self.visible(other_id).key)

    # ---- shared ----

    @property
    def _username(self) -> str:
        return self._viewer.user.username if self._viewer.user else ""

    @property
    def _name(self) -> str:
        """The name the job's history shows. What the planner did for someone says so there too."""
        name: str = self._viewer.user.name if self._viewer.user else ""
        return f"{name} (through the planner)" if name and self._via == "planner" else name

    @property
    def _by(self) -> str | None:
        """Who the job's history names. What a coding tool answers over MCP is no person's decision, so it is not
        written as ``user:``. What someone asked the planner for is theirs, as on the page (ADR 0037)."""
        if self._via == "mcp":
            return f"mcp:{self._username}" if self._username else "mcp"
        return f"user:{self._username}" if self._username else None

    def _signed_in(self) -> None:
        if self._viewer.user is None:
            raise JobError("jobs cannot be assigned: sign-in is off")

    def _holder(self, job: Job, username: str, team: str) -> str:
        """Who is named, as a job writes it, when the job may be given to them. "" for nobody."""
        username, team = username.strip().lower(), team.strip().lower()
        if username and team:
            raise JobError("name a user or a team, not both")
        if team:
            if team not in {t.slug for t in self.teams()}:
                raise JobError(f'there is no team "{team}"')
            return team_holder(team)
        if username and username not in {u.username for u in self.assignable(job)}:
            raise JobError(f'"{username}" is no active user who sees {job.project}')
        return username

    def _check_agreed(self, job: Job, wanted: Sequence[Proposal]) -> None:
        """A person may change or leave out what an agent proposed, but not send it to a project it did not name."""
        projects: set[str] = {each.project for each in self._jobs.proposed(job)} | {""}
        known: set[str] = {t.slug for t in self.teams()}
        for each in wanted:
            if each.project not in projects:
                raise JobError(f'no sub job was proposed for "{each.project}"')
            if each.team and each.team not in known:
                raise JobError(f'there is no team "{each.team}"')

    def _record(self, job_id: int, action: Action, **detail: object) -> None:
        """Write the change to the log. It is made already, so a log that cannot be written does not undo or repeat
        it: the process's own log keeps the line instead."""
        if self._jobs.activity is None:
            return
        try:
            self._jobs.activity.add(
                job_id, self._username, self._via, action, detail, self._planner_message
            )
        except ActivityError as e:
            log.error(
                "not in the log of %s: %s by %r via %s, %s: %s",
                job_key(job_id), action, self._username, self._via, detail, e,
            )
