"""One worker: the loop that runs a job's agent steps.

A job is claimed (a lease the worker renews while it works), its step's deployed agent runs once, and the job is
moved with the engine and saved. The engine decides the next step; the agent only answers. A step the worker cannot
run waits with a note instead of failing: there is no agent of that name, or no model key. A failed run is retried
after a back-off, and the third failure sends the job to ``escalate_to`` with the error as the reason.

A person who moves the job while the agent runs wins: the worker's save names the version it read, fails, and the
worker drops its result.
"""

import logging
import threading
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Final

from mfactory_agents import AgentLoader, AgentResult, AgentRunner, missing_keys
from mfactory_agents.model import AgentError, AgentSpec
from mfactory_agents.snapshot import agent_from_deployment
from mfactory_agents.store import AgentStore, Deployment
from mfactory_core.jobs import (
    Job,
    JobConflictError,
    JobError,
    JobFile,
    JobStore,
    escalate,
    input_text,
    move,
    outcomes,
)
from mfactory_core.pipes.model import PipeError
from mfactory_core.pipes.resolve import pipeline_from_declaration

log = logging.getLogger("mfactory.worker")

REVIEWER: Final = "reviewer"
"""The agent a ``review`` step runs. An ``agent`` step runs the agent named after the step."""
STEP_TYPES: Final[tuple[str, ...]] = ("agent", "review")


def agent_name_for(step_name: str, step_type: str) -> str:
    return REVIEWER if step_type == "review" else step_name


@dataclass(frozen=True, slots=True)
class WorkerSettings:
    lease_seconds: float = 120.0
    """How long a claim lasts without being renewed. A worker that died leaves its job after this long."""
    poll_seconds: float = 2.0
    """The wait when no job is due."""
    max_attempts: int = 3
    """A step that fails this many times goes to ``escalate_to``."""
    retry_seconds: float = 30.0
    """The wait after a first failure; it doubles with each attempt."""
    park_seconds: float = 300.0
    """The wait before a step that cannot run is looked at again, so a later deploy is picked up."""


class _Lease:
    """Keeps a claim alive on a thread while an agent runs, as a ``with`` block."""

    def __init__(self, jobs: JobStore, job_id: int, worker: str, settings: WorkerSettings) -> None:
        self._jobs, self._job_id, self._worker, self._settings = jobs, job_id, worker, settings
        self._done = threading.Event()
        self._thread = threading.Thread(target=self._renew, daemon=True)

    def __enter__(self) -> None:
        self._thread.start()

    def __exit__(self, *exc: object) -> None:
        self._done.set()
        self._thread.join()

    def _renew(self) -> None:
        while not self._done.wait(self._settings.lease_seconds / 3):
            try:
                self._jobs.renew(self._job_id, self._worker, self._settings.lease_seconds)
            except JobError as e:  # the next renewal tries again; the save checks the version anyway
                log.warning("job %s: cannot renew the claim: %s", self._job_id, e)


class Worker:
    """Takes its collaborators, so a test passes fakes: the stores, the loader of default agents, a runner."""

    def __init__(
        self,
        name: str,
        jobs: JobStore,
        deployments: AgentStore,
        loader: AgentLoader,
        runner: AgentRunner,
        env: Mapping[str, str],
        snapshots: Path,
        settings: WorkerSettings | None = None,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._name = name
        self._jobs = jobs
        self._deployments = deployments
        self._loader = loader
        self._runner = runner
        self._env = env
        self._snapshots = snapshots
        self._settings: WorkerSettings = settings or WorkerSettings()
        self._clock = clock

    def run_forever(self, stop: threading.Event) -> None:
        while not stop.is_set():
            try:
                worked: bool = self.run_one()
            except JobError as e:  # the database is down or not ready: wait, and ask again
                log.error("cannot reach the job store: %s", e)
                worked = False
            if not worked:
                stop.wait(self._settings.poll_seconds)

    def run_one(self) -> bool:
        """Claim one job and do its step. False when no job was due."""
        job: Job | None = self._jobs.claim(self._name, STEP_TYPES, self._settings.lease_seconds)
        if job is None:
            return False
        try:
            self._step(job)
        except JobConflictError:
            log.info("job %s: moved by someone else meanwhile, so the result is dropped", job.id)
        except PipeError as e:  # the job's own copy of its pipe is damaged: say so, and leave it to a person
            self._park(job, f"the job's pipe cannot be rebuilt: {e}")
        return True

    def _step(self, job: Job) -> None:
        pipeline = pipeline_from_declaration(job.pipe, job.pipe_declaration, f"job {job.id}")
        if job.attempts > self._settings.max_attempts:  # claimed again after a worker died mid-run
            self._jobs.save(escalate(job, pipeline, f"a worker failed {job.attempts - 1} times on this step"))
            return
        agent_name: str = agent_name_for(job.step, job.step_type)
        try:
            agent: AgentSpec | None = self._find(agent_name)
        except AgentError as e:
            return self._fail(job, f"the deployed {agent_name} agent cannot be loaded: {e}")
        if agent is None:
            return self._park(job, f'no agent "{agent_name}": deploy one with that name, or report the outcome by hand')
        absent: list[str] = missing_keys([agent], self._env)
        if absent:
            return self._park(job, f"{agent_name} needs {', '.join(absent)} in the worker's environment")

        text: str = input_text(job, self._jobs.files(job.id))
        try:
            with _Lease(self._jobs, job.id, self._name, self._settings):
                result: AgentResult = self._runner.run(agent, text)
        except Exception as e:  # a model, a tool or the network can raise anything: this step failed, not the worker
            return self._fail(job, f"{agent_name} failed: {type(e).__name__}: {e}")
        if result.outcome is None:
            return self._fail(job, f"{agent_name} did not end with OUTCOME: <{' | '.join(agent.outcomes)}>")
        if result.outcome not in outcomes(job, pipeline):
            return self._fail(
                job, f'step "{job.step}" takes {", ".join(outcomes(job, pipeline))}, not {result.outcome}'
            )
        moved: Job = move(job, pipeline, result.outcome, by=f"agent:{agent_name}")
        written: JobFile = JobFile(f"{job.step}.md", job.step, result.text, self._clock())
        self._jobs.save(moved, [written])
        log.info("job %s: %s -> %s (%s)", job.id, job.step, moved.step, result.outcome)

    def _find(self, name: str) -> AgentSpec | None:
        """The latest deployment of ``name``, else the default agent of that name, else None. Never a draft."""
        deployed: list[Deployment] = self._deployments.deployments(name)
        if deployed:
            return agent_from_deployment(deployed[0], self._snapshots)
        return self._loader.load(None).agents.get(name)

    def _park(self, job: Job, note: str) -> None:
        """The step cannot run yet. Wait with the reason shown, and do not count it as an attempt."""
        log.info("job %s: %s", job.id, note)
        self._release(job, note, self._settings.park_seconds, attempts=job.attempts - 1)

    def _fail(self, job: Job, error: str) -> None:
        log.warning("job %s: %s (attempt %s)", job.id, error, job.attempts)
        if job.attempts >= self._settings.max_attempts:
            pipeline = pipeline_from_declaration(job.pipe, job.pipe_declaration, f"job {job.id}")
            self._jobs.save(escalate(job, pipeline, f"{error}; failed {job.attempts} times"))
            return
        wait: float = self._settings.retry_seconds * 2 ** (job.attempts - 1)
        self._release(job, f"{error}. Trying again", wait, attempts=job.attempts)

    def _release(self, job: Job, note: str, wait_seconds: float, *, attempts: int) -> None:
        self._jobs.release(
            job.id, self._name, note=note, run_after=self._clock() + timedelta(seconds=wait_seconds), attempts=attempts
        )
