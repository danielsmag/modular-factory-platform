"""The worker: runs a step's deployed agent, waits at a step it cannot run, escalates a step that keeps failing."""

from datetime import UTC, datetime, timedelta
from pathlib import Path

from fakes import MemoryJobStore

from mfactory_agents import AgentLoader, AgentResult, AgentSpec, agent_from_deployment, spec_json
from mfactory_agents.store import Deployment
from mfactory_core.jobs import Job, JobFile, input_text, start
from mfactory_core.pipes import Pipeline, load_pipes
from mfactory_worker import Worker, WorkerSettings


class Clock:
    def __init__(self) -> None:
        self.now: datetime = datetime(2026, 12, 12, 12, 0, tzinfo=UTC)

    def __call__(self) -> datetime:
        return self.now


class FakeRunner:
    """Answers from a list, one per run, and remembers what each run was given."""

    def __init__(self, answers: list[AgentResult]) -> None:
        self.answers = answers
        self.asked: list[tuple[str, str]] = []

    def run(self, agent: AgentSpec, text: str) -> AgentResult:
        self.asked.append((agent.name, text))
        return self.answers.pop(0)


class Deployed:
    """The deployments half of AgentStore: just the snapshots a test puts in."""

    def __init__(self, *rows: Deployment) -> None:
        self.rows = rows

    def deployments(self, name: str) -> list[Deployment]:
        return [d for d in reversed(self.rows) if d.name == name]


def test_the_worker_runs_intake_then_waits_at_a_step_with_no_agent(tmp_path: Path) -> None:
    # An `intake` draft in a home that adds a tool, deployed as the snapshot of its files.
    home: Path = tmp_path / "home"
    (home / "agents" / "intake").mkdir(parents=True)
    (home / "agents" / "intake" / "agent.yaml").write_text("extends: intake\nextra_tools: [lookup]\n")
    (home / "agents" / "intake" / "tools.py").write_text(
        'def lookup(id: str) -> str:\n    """Finds it."""\n    return id\n'
    )
    loader = AgentLoader()
    draft: AgentSpec = loader.load(home).get("intake")
    snapshot = Deployment(
        1, "intake", 1, draft.content_hash, spec_json(draft), loader.files(draft), None, datetime.now(UTC)
    )
    rebuilt: AgentSpec = agent_from_deployment(snapshot, tmp_path / "snapshots")
    assert rebuilt.content_hash == draft.content_hash
    assert (tmp_path / "snapshots" / f"intake-{draft.content_hash[:12]}" / "tools.py").read_text() == snapshot.files[
        "tools.py"
    ]

    clock = Clock()
    jobs = MemoryJobStore(clock)
    pipe: Pipeline = load_pipes(tmp_path).get("default")
    runner = FakeRunner([AgentResult("Clear enough.\nOUTCOME: ACCEPT", "ACCEPT")])
    worker = Worker(
        "w1",
        jobs,
        Deployed(snapshot),
        loader,
        runner,
        {"ANTHROPIC_API_KEY": "k"},
        tmp_path / "snapshots",
        WorkerSettings(),
        clock,
    )  # type: ignore[arg-type]  # Deployed is the half of AgentStore the worker uses
    job: Job = jobs.create(start(pipe, project="shop", title="Printing fails", text="Page 2 is blank."))

    assert worker.run_one() is True
    assert (jobs.rows[1].step, jobs.rows[1].history[-1].by) == ("spec", "agent:intake")
    assert [(f.name, f.body) for f in jobs.files(1)] == [("intake.md", "Clear enough.\nOUTCOME: ACCEPT")]
    assert runner.asked[0][0] == "intake" and "# Printing fails" in runner.asked[0][1]

    # `spec` has no agent: no snapshot and no default of that name. The job waits, with the reason, and is not due.
    assert worker.run_one() is True
    assert (jobs.rows[1].step, jobs.rows[1].attempts) == ("spec", 0)
    assert jobs.rows[1].note.startswith('no agent "spec"')
    assert worker.run_one() is False
    clock.now += timedelta(minutes=6)  # it is looked at again, and waits again
    assert worker.run_one() is True and worker.run_one() is False

    # A step whose agent never ends with an OUTCOME is tried three times, then the job escalates with the error.
    other: Job = jobs.create(start(pipe, project="shop", title="Slow checkout", text=""))
    runner.answers = [AgentResult("I think so.", None)] * 3
    for _ in range(5):  # job 1 is looked at again in between: it still has no agent
        worker.run_one()
        clock.now += timedelta(minutes=5)
    escalated: Job = jobs.rows[other.id]
    assert (escalated.step, escalated.status) == ("escalated", "waiting")
    assert (
        "did not end with OUTCOME" in escalated.history[-1].reason and "failed 3 times" in escalated.history[-1].reason
    )
    assert input_text(job, [JobFile("intake.md", "intake", "ok", clock())]).endswith("### intake.md\n\nok\n")
