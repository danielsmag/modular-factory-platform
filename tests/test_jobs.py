"""Jobs: the engine over the built-in pipe."""

from dataclasses import replace
from pathlib import Path

import pytest

from mfactory_core.jobs import Job, OutcomeError, move, outcomes, start
from mfactory_core.pipes import Pipeline, load_pipes
from mfactory_core.pipes.resolve import pipeline_from_declaration


def test_a_job_walks_the_default_pipe(tmp_path: Path) -> None:
    pipe: Pipeline = load_pipes(tmp_path).get("default")  # a repository with no factory/ runs the built-in pipe
    job: Job = start(pipe, project="shop", title="Printing fails", text="Page 2 is blank.")
    assert (job.step, job.status, job.step_type) == ("intake", "running", "agent")
    assert pipeline_from_declaration(job.pipe, job.pipe_declaration).digest == job.pipe_digest

    # NEEDS-INFO has max 2: the third time in a row goes to escalate_to instead of asking again.
    for _ in range(2):
        job = move(job, pipe, "NEEDS-INFO")
        assert (job.step, job.status) == ("ask-author", "waiting")
        assert "MERGED" in outcomes(job, pipe)  # a person may say they merged by hand at any human step
        job = move(job, pipe, "ANSWER", by="ana")
    job = move(job, pipe, "NEEDS-INFO")
    assert (job.step, job.history[-1].reason) == ("escalated", "max 2 reached for intake.NEEDS-INFO")
    job = move(job, pipe, "FEEDBACK")  # any outcome at escalate_to clears the counts
    assert (job.step, dict(job.taken)) == ("build", {"escalated.FEEDBACK": 1})
    job = move(job, pipe, "BLOCKED")
    job = move(job, pipe, "REJECT")
    assert (job.status, job.step_type, job.finished_at is not None, outcomes(job, pipe)) == (
        "rejected",
        "end",
        True,
        [],
    )
    with pytest.raises(OutcomeError, match="has finished"):
        move(job, pipe, "FEEDBACK")

    # The happy path: switched-off steps are passed by their skip edge, and a hand merge finishes the job.
    job = move(start(pipe, project="shop", title="Add dark mode", text=""), pipe, "ACCEPT")
    job = move(job, pipe, "DONE")
    assert job.step == "build" and [(e.step, e.skipped) for e in job.history][-1] == ("spec-approval", True)
    job = move(job, pipe, "READY")
    with pytest.raises(OutcomeError, match='step "gate" takes PASS, FAIL, not MAYBE'):
        move(job, pipe, "MAYBE")
    for outcome in ("PASS", "PASS", "APPROVE"):
        job = move(job, pipe, outcome)
    assert (job.step, job.status) == ("ready-to-merge", "waiting")
    job = move(replace(job, attempts=2, note="x"), pipe, "MERGED", by="ana")
    assert (job.status, job.attempts, job.note) == ("done", 0, "")
    assert [(e.step, e.outcome, e.skipped) for e in job.history[-3:]] == [
        ("ready-to-merge", "MERGED", False),
        ("ready-to-verify", "VERIFY", True),
        ("verify", "PASS", True),
    ]
