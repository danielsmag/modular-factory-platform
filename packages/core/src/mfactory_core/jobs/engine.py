"""The engine: where a job goes next. Plain functions over a job and its pipe, with no database or model.

The API and the worker both call these functions and save what they return, so both follow the same rules:

- A switched-off step is passed through by its ``skip`` edge. Passing through never counts toward ``max``.
- ``max`` on an edge is "this many times in a row": taking an outcome clears the counts of the step's other
  outcomes. When an outcome's count has already reached its ``max``, the job goes to ``escalate_to``.
- Any outcome at the ``escalate_to`` step clears every count.
- ``done``, ``rejected`` and ``failed`` finish the job.
- A person who merged by hand reports ``MERGED`` at a human step. The job continues from the merge step's
  ``MERGED`` edge, as if that step had run, or finishes as ``done`` when the pipe has no merge step.
- A step with ``manual: true`` is done by a person: the job waits there, as at a human step, so no worker claims
  it, and the person ends it with one of the step's own outcomes.
"""

from dataclasses import replace
from datetime import UTC, datetime
from typing import Final

from mfactory_core.jobs.model import END_STEP_TYPE, HistoryEntry, IssueRef, Job, JobError, JobStatus, OutcomeError
from mfactory_core.pipes.graph import END_STATES, live_edges
from mfactory_core.pipes.model import Edge, Pipeline, Step
from mfactory_core.usage import TokenUsage

MERGED_BY_HAND: Final = "MERGED"


def start(
    pipeline: Pipeline,
    *,
    project: str,
    title: str,
    text: str,
    issue: IssueRef | None = None,
    at: datetime | None = None,
) -> Job:
    """A new job at the pipe's ``start`` step (or past it, when it is switched off). Not saved yet: ``id`` is 0."""
    when: datetime = at or datetime.now(UTC)
    job: Job = Job(
        id=0,
        project=project,
        pipe=pipeline.name,
        pipe_digest=pipeline.digest,
        pipe_declaration=pipeline.to_declaration(),
        title=title,
        text=text,
        status="running",
        step=pipeline.start,
        step_type=pipeline.steps[pipeline.start].type,
        created_at=when,
        issue=issue,
    )
    return _enter(job, pipeline, pipeline.start, when)


def outcomes(job: Job, pipeline: Pipeline) -> list[str]:
    """The outcomes the job's step takes now. None once the job has finished."""
    if not job.open:
        return []
    step: Step = pipeline.steps[job.step]
    found: list[str] = list(live_edges(step))
    if step.type == "human" and MERGED_BY_HAND not in found:
        found.append(MERGED_BY_HAND)
    return found


def move(
    job: Job,
    pipeline: Pipeline,
    outcome: str,
    *,
    reason: str = "",
    by: str | None = None,
    usage: TokenUsage | None = None,
    at: datetime | None = None,
) -> Job:
    """The job after its step ends with ``outcome``. Raises OutcomeError for an outcome the step does not take.

    ``usage`` is what the step's agent used, kept in the history entry.
    """
    when: datetime = at or datetime.now(UTC)
    allowed: list[str] = outcomes(job, pipeline)
    if outcome not in allowed:
        if not job.open:
            raise OutcomeError(f"job {job.id} has finished ({job.status})")
        raise OutcomeError(f'step "{job.step}" takes {", ".join(allowed)}, not {outcome}')
    step: Step = pipeline.steps[job.step]
    if outcome not in step.on:  # MERGED at a human step that has no such edge
        return _merged_by_hand(job, pipeline, reason=reason, by=by, at=when)

    taken: dict[str, int] = {} if job.step == pipeline.escalate_to else dict(job.taken)
    for other in step.on:
        if other != outcome:
            taken.pop(f"{job.step}.{other}", None)
    key: str = f"{job.step}.{outcome}"
    edge: Edge = step.on[outcome]
    target: str = edge.to
    if edge.max is not None and taken.get(key, 0) >= edge.max:
        target = pipeline.escalate_to
        reason = f"max {edge.max} reached for {key}" + (f": {reason}" if reason else "")
    else:
        taken[key] = taken.get(key, 0) + 1
    entry = HistoryEntry(step=job.step, outcome=outcome, to=target, at=when, reason=reason, by=by, usage=usage)
    return _enter(replace(job, taken=taken, history=(*job.history, entry)), pipeline, target, when)


def escalate(job: Job, pipeline: Pipeline, reason: str, *, at: datetime | None = None) -> Job:
    """The job sent to ``escalate_to`` with no outcome, such as after its agent failed every attempt."""
    if not job.open:
        raise OutcomeError(f"job {job.id} has finished ({job.status})")
    when: datetime = at or datetime.now(UTC)
    entry = HistoryEntry(step=job.step, outcome=None, to=pipeline.escalate_to, at=when, reason=reason)
    return _enter(replace(job, history=(*job.history, entry)), pipeline, pipeline.escalate_to, when)


def _merged_by_hand(job: Job, pipeline: Pipeline, *, reason: str, by: str | None, at: datetime) -> Job:
    merge: Step | None = next((s for s in pipeline.steps.values() if s.type == "merge" and "MERGED" in s.on), None)
    target: str = merge.on["MERGED"].to if merge is not None else "done"
    entry: HistoryEntry = HistoryEntry(
        step=job.step, outcome=MERGED_BY_HAND, to=target, at=at, reason=reason or "merged by hand", by=by
    )
    return _enter(replace(job, history=(*job.history, entry)), pipeline, target, at)


def _enter(job: Job, pipeline: Pipeline, name: str, at: datetime) -> Job:
    """The job arrived at ``name``: pass switched-off steps, finish at an end state, else wait in the step."""
    history: list[HistoryEntry] = list(job.history)
    passed: set[str] = set()
    while name not in END_STATES and not pipeline.steps[name].enabled:
        step: Step = pipeline.steps[name]
        if name in passed or step.skip is None:
            raise JobError(f'pipe "{pipeline.name}": step "{name}" is switched off and has no way past it')
        passed.add(name)
        to: str = live_edges(step)[step.skip].to
        history.append(HistoryEntry(step=name, outcome=step.skip, to=to, at=at, reason="switched off", skipped=True))
        name = to
    moved: Job = replace(job, history=tuple(history), attempts=0, note="")
    if name in END_STATES:
        status: JobStatus = name  # type: ignore[assignment]  # END_STATES are the end statuses
        return replace(moved, step=name, step_type=END_STEP_TYPE, status=status, finished_at=at)
    step_type: str = pipeline.steps[name].type
    by_a_person: bool = step_type == "human" or pipeline.steps[name].options.get("manual") is True
    return replace(moved, step=name, step_type=step_type, status="waiting" if by_a_person else "running")
