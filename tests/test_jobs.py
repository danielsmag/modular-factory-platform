"""Jobs: the engine over the built-in pipe."""

import os
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from mfactory_core.jobs import Job, JobConflictError, OutcomeError, PostgresJobStore, move, outcomes, start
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

    # The happy path: a person approves the spec, switched-off steps are passed by their skip edge, and a hand merge
    # finishes the job.
    job = move(start(pipe, project="shop", title="Add dark mode", text=""), pipe, "ACCEPT")
    job = move(job, pipe, "DONE")
    assert (job.step, job.status) == ("spec-approval", "waiting")  # a person approves the spec before the build
    job = move(job, pipe, "APPROVE", by="ana")
    assert job.step == "build"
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


@pytest.mark.skipif(not os.environ.get("MFACTORY_TEST_DATABASE_URL"), reason="set MFACTORY_TEST_DATABASE_URL to run")
def test_two_claims_never_take_one_job(tmp_path: Path) -> None:
    url: str = os.environ["MFACTORY_TEST_DATABASE_URL"]
    first, second = PostgresJobStore(url), PostgresJobStore(url)
    pipe: Pipeline = load_pipes(tmp_path).get("default")
    created: Job = first.create(start(pipe, project="claims", title="One job", text=""))
    taken: Job | None = first.claim("w1", ("agent",), 60)
    assert taken is not None and (taken.attempts, taken.version) == (1, 1)  # a claim is not a move
    assert second.claim("w2", ("agent",), 60) is None  # w1 holds it
    assert second.renew(created.id, "w2", 60) is False and first.renew(created.id, "w1", 60) is True
    assert taken.working and second.get(created.id).working  # type: ignore[union-attr]

    first.release(created.id, "w1", note="waiting", run_after=datetime.now(UTC) + timedelta(hours=1), attempts=0)
    assert second.claim("w2", ("agent",), 60) is None  # released, but not due for an hour
    assert not second.get(created.id).working  # type: ignore[union-attr]
    first.release(created.id, "w1", note="", run_after=datetime.now(UTC), attempts=0)  # w1 no longer holds it: nothing
    again: Job | None = second.claim("w2", ("agent",), 0.01)
    assert again is None  # still not due: the last release did nothing

    # Saved against the version the claim read, a move clears the claim; a second save of that version fails.
    moved: Job = move(taken, pipe, "REJECT")
    saved: Job = first.save(moved)
    with pytest.raises(JobConflictError):
        second.save(replace(moved, step="build"))
    assert (saved.version, saved.status, first.get(created.id).step) == (2, "rejected", "rejected")  # type: ignore[union-attr]
