"""The worker: runs a step's deployed agent, waits at a step it cannot run, escalates a step that keeps failing.

An agent with a workspace works on the job's repository in the sandbox, and what it changes is committed.
"""

import io
import tarfile
import threading
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import BinaryIO

import pytest
from dependency_injector import providers
from fakes import MemoryJobStore, MemoryTraceStore
from fastapi.testclient import TestClient

from mfactory_agents import (
    AgentLoader,
    AgentResult,
    AgentSpec,
    RunListener,
    TextDelta,
    TextDone,
    TokensUsed,
    ToolCall,
    ToolEnded,
    ToolStarted,
    agent_from_deployment,
    spec_json,
)
from mfactory_agents.runner import AgentTool
from mfactory_agents.store import Deployment
from mfactory_api.container import Container
from mfactory_core.github import NewTreeEntry, PullRequest
from mfactory_core.jobs import IssueRef, Job, JobFile, JobStoreState, Run, input_text, move, start
from mfactory_core.pipes import Pipeline, load_pipes
from mfactory_core.projects import Subscription
from mfactory_core.redact import Redactor
from mfactory_core.usage import TokenUsage
from mfactory_sandbox import Workspaces, make_server
from mfactory_worker import SandboxClient, SandboxError, Worker, WorkerSettings
from mfactory_worker.trace_writer import TraceWriter
from mfactory_worker.workspace_runs import WorkspaceRuns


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

    def run(self, agent: AgentSpec, text: str, listener: RunListener | None = None) -> AgentResult:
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

    # `spec` reads the project's files, and this worker has no sandbox. The job waits, with the reason, and is not due.
    assert worker.run_one() is True
    assert (jobs.rows[1].step, jobs.rows[1].attempts) == ("spec", 0)
    assert jobs.rows[1].note.startswith("spec works on the project's files")
    assert worker.run_one() is False
    clock.now += timedelta(minutes=6)  # it is looked at again, and waits again
    assert worker.run_one() is True and worker.run_one() is False

    # A step whose agent never ends with an OUTCOME is tried three times, then the job escalates with the error.
    other: Job = jobs.create(start(pipe, project="shop", title="Slow checkout", text=""))
    runner.answers = [AgentResult("I think so.", None)] * 3
    for _ in range(5):  # job 1 is looked at again in between: it still has no sandbox
        worker.run_one()
        clock.now += timedelta(minutes=5)
    escalated: Job = jobs.rows[other.id]
    assert (escalated.step, escalated.status) == ("escalated", "waiting")
    assert (
        "did not end with OUTCOME" in escalated.history[-1].reason and "failed 3 times" in escalated.history[-1].reason
    )
    assert input_text(job, [JobFile("intake.md", "intake", "ok", clock())]).endswith("### intake.md\n\nok\n")


class Narrating:
    """Stands in for a model that writes a few words, reads a file, and answers, telling its listener as it goes."""

    def run(
        self, agent: AgentSpec, text: str, tools: Sequence[AgentTool] = (), listener: RunListener | None = None
    ) -> AgentResult:
        assert listener is not None
        for words in ("Looking ", "at it."):
            listener(TextDelta(0, words))
        listener(TextDone(0))
        listener(ToolStarted("c1", "read_file", {"path": "a.py"}))
        listener(ToolEnded("c1", "print()"))
        listener(TextDelta(1, "Fine.\nOUTCOME: ACCEPT"))
        listener(TextDone(1))
        listener(TokensUsed(TokenUsage(10, 5)))
        calls = (ToolCall("read_file", {"path": "a.py"}),)
        return AgentResult("Fine.\nOUTCOME: ACCEPT", "ACCEPT", calls, TokenUsage(10, 5))


def test_a_run_is_kept_as_it_happens_and_the_api_gives_it_back(tmp_path: Path) -> None:
    jobs, traces = MemoryJobStore(), MemoryTraceStore()
    pipe: Pipeline = load_pipes(tmp_path).get("default")
    job: Job | None = jobs.create(start(pipe, project="shop", title="Printing fails", text="Page 2 is blank."))
    assert job is not None
    worker = Worker(
        "w1", jobs, Deployed(), AgentLoader(), Narrating(), {"ANTHROPIC_API_KEY": "k"}, tmp_path / "snapshots",
        traces=traces,
    )  # type: ignore[arg-type]  # Deployed is the half of AgentStore the worker uses

    assert worker.run_one() is True
    (run,) = traces.runs(job.id)
    assert (run.step, run.agent, run.worker) == ("intake", "intake", "w1")
    assert (run.status, run.outcome) == ("succeeded", "ACCEPT")
    assert run.usage == TokenUsage(10, 5) and run.ended_at is not None

    container = Container(env={})
    container.job_store.override(providers.Object(JobStoreState(jobs, traces=traces)))
    client = TestClient(container.app(), base_url="http://127.0.0.1")
    shown = client.get(f"/api/v1/jobs/{job.id}").json()
    assert [(r["id"], r["step"], r["status"]) for r in shown["runs"]] == [(run.id, "intake", "succeeded")]

    body = client.get(f"/api/v1/jobs/{job.id}/runs/{run.id}/events").json()
    by_seq = sorted(body["events"], key=lambda e: e["seq"])
    assert [(e["kind"], e["data"].get("text"), e["data"].get("name")) for e in by_seq] == [
        ("text", "Looking at it.", None),
        ("tool", None, "read_file"),
        ("text", "Fine.\nOUTCOME: ACCEPT", None),
    ]
    assert (by_seq[1]["data"]["status"], by_seq[1]["data"]["output"]) == ("ok", "print()")
    assert all(e["data"]["done"] for e in by_seq if e["kind"] == "text")
    # A page that has seen the events asks again from the cursor, and is given nothing until something changes.
    again = client.get(f"/api/v1/jobs/{job.id}/runs/{run.id}/events", params={"after": body["cursor"]}).json()
    assert again["events"] == [] and again["cursor"] == body["cursor"]
    assert client.get(f"/api/v1/jobs/{job.id + 1}/runs/{run.id}/events").status_code == 404


class Spending:
    """A model that reports its tokens twice, and looks at what the trace says about the run in between."""

    def __init__(self, traces: MemoryTraceStore, job_id: int) -> None:
        self._traces, self._job_id = traces, job_id
        self.midway: Run | None = None

    def run(
        self, agent: AgentSpec, text: str, tools: Sequence[AgentTool] = (), listener: RunListener | None = None
    ) -> AgentResult:
        assert listener is not None
        listener(TokensUsed(TokenUsage(1000, 200, cache_read_tokens=400)))
        (self.midway,) = self._traces.runs(self._job_id)  # the run is still going on, and already says what it cost
        listener(TokensUsed(TokenUsage(2000, 500, cache_read_tokens=1200)))
        return AgentResult("Fine.\nOUTCOME: ACCEPT", "ACCEPT", (), TokenUsage(2000, 500, cache_read_tokens=1200))


def test_the_tokens_and_cost_of_a_run_are_kept_while_it_goes_on(tmp_path: Path) -> None:
    jobs, traces = MemoryJobStore(), MemoryTraceStore()
    pipe: Pipeline = load_pipes(tmp_path).get("default")
    job: Job | None = jobs.create(start(pipe, project="shop", title="Printing fails", text="Page 2 is blank."))
    assert job is not None
    runner = Spending(traces, job.id)
    worker = Worker(
        "w1", jobs, Deployed(), AgentLoader(), runner, {"ANTHROPIC_API_KEY": "k"}, tmp_path / "snapshots", traces=traces
    )  # type: ignore[arg-type]  # Deployed is the half of AgentStore the worker uses

    assert worker.run_one() is True
    # claude-sonnet-5-5: $2 in, $10 out, $0.10 a cached token. 600 fresh + 400 cached in, 200 out.
    assert runner.midway is not None and runner.midway.status == "running"
    assert runner.midway.usage == TokenUsage(1000, 200, cache_read_tokens=400)
    assert runner.midway.cost == Decimal("0.003240")
    (run,) = traces.runs(job.id)
    assert (run.status, run.usage, run.cost) == (
        "succeeded",
        TokenUsage(2000, 500, cache_read_tokens=1200),
        Decimal("0.006720"),
    )


def test_a_secret_never_reaches_the_trace() -> None:
    key, token = "known-model-key-1234", "ghp_" + "a1B2c3D4e5" * 3
    traces = MemoryTraceStore()
    run = traces.start_run(1, step="spec", visit=1, attempt=1, agent="spec", model="m", worker="w1")
    writer = TraceWriter(traces, run, redactor=Redactor([key]))

    writer(ToolStarted("c1", "run", {"command": f"curl -H 'Authorization: Bearer {key}'"}))
    writer(ToolEnded("c1", f"KEY={key}\nTOKEN={token}\n"))
    for part in ("The key is known-mod", "el-key-1234, ok."):  # a secret that arrives in two pieces
        writer(TextDelta(0, part))
    writer(TextDone(0))
    writer.note(f"pushed with {token}")
    writer.finish("failed", error=f"401 for {key}")

    kept = str([(e.kind, e.data) for e in traces.events(run.id)]) + str(traces.run(run.id))
    assert key not in kept and token not in kept
    assert kept.count("[secret]") >= 6


# ---- an agent that works on the job's repository ----


class FakeGitHub:
    """One repository, acme/shop: ``main`` is at commit ``c1``. Keeps what it is asked to make."""

    FILES: dict[str, bytes] = {"README.md": b"# Shop\n", "AGENTS.md": b"Run the tests."}

    def __init__(self) -> None:
        self.tarballs: list[str] = []
        self.blobs: dict[str, bytes] = {}
        self.trees: list[tuple[str, list[NewTreeEntry]]] = []
        self.commits: list[tuple[str, str, list[str]]] = []
        self.refs: dict[str, str] = {}
        self.pulls: list[dict[str, object]] = []

    def head(self, repo: str, branch: str | None) -> str:
        return "c1"

    def default_branch(self, repo: str) -> str:
        return "main"

    def commit_tree(self, repo: str, commit: str) -> str:
        return "t1"

    def tarball(self, repo: str, commit: str, out: BinaryIO) -> None:
        self.tarballs.append(commit)
        with tarfile.open(fileobj=out, mode="w:gz") as tar:
            for path, data in self.FILES.items():
                member = tarfile.TarInfo(f"acme-shop-{commit}/{path}")
                member.size = len(data)
                tar.addfile(member, io.BytesIO(data))

    def blob(self, repo: str, sha: str) -> bytes:
        return self.blobs[sha]

    def create_blob(self, repo: str, content: bytes) -> str:
        sha = f"blob{len(self.blobs) + 1}"
        self.blobs[sha] = content
        return sha

    def create_tree(self, repo: str, base_tree: str, entries: Sequence[NewTreeEntry]) -> str:
        self.trees.append((base_tree, list(entries)))
        return f"t{len(self.trees) + 1}"

    def create_commit(self, repo: str, message: str, tree: str, parents: Sequence[str]) -> str:
        self.commits.append((message, tree, list(parents)))
        return f"c{len(self.commits) + 1}"

    def ref(self, repo: str, branch: str) -> str | None:
        return self.refs.get(branch)

    def create_ref(self, repo: str, branch: str, commit: str) -> None:
        self.refs[branch] = commit

    def update_ref(self, repo: str, branch: str, commit: str) -> None:
        self.refs[branch] = commit

    def compare_diff(self, repo: str, base: str, head: str) -> str:
        return "".join(f"+++ b/{e.path}\n" for _, entries in self.trees for e in entries)

    def create_pull(self, repo: str, *, head: str, base: str, title: str, body: str, draft: bool) -> PullRequest:
        self.pulls.append({"head": head, "base": base, "title": title, "body": body, "draft": draft})
        return PullRequest(12, f"https://github.com/{repo}/pull/12")


class Shop:
    """The one project the home follows."""

    def get(self, project: str) -> Subscription:
        return Subscription(name="shop", repo="acme/shop", file="projects/shop.yaml", branch="main")


class Builder:
    """Stands in for the model: writes a file with the `write_file` tool it was given, or none, and says READY."""

    def __init__(self, writes: bool = True) -> None:
        self.writes = writes
        self.asked: list[tuple[str, str, list[str]]] = []

    def run(
        self, agent: AgentSpec, text: str, tools: Sequence[AgentTool] = (), listener: RunListener | None = None
    ) -> AgentResult:
        named = {tool.__name__: tool for tool in tools}
        self.asked.append((agent.name, text, sorted(named)))
        calls: tuple[ToolCall, ...] = ()
        if self.writes:
            assert named["write_file"]("hello.py", "print('hello')\n") == "wrote hello.py: 1 lines"
            assert "AGENTS.md" in named["list_files"](".")
            calls = (ToolCall("write_file", {"path": "hello.py"}),)
        return AgentResult("Added hello.py.\nOUTCOME: READY", "READY", calls, TokenUsage(1200, 300))


@contextmanager
def serving(root: Path) -> Iterator[SandboxClient]:
    server = make_server(Workspaces(root, isolate=False), "s" * 32, "127.0.0.1", 0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield SandboxClient(f"http://127.0.0.1:{server.server_address[1]}", "s" * 32)
    finally:
        server.shutdown()
        server.server_close()


def test_build_commits_to_the_jobs_branch_and_opens_a_draft_pr(tmp_path: Path) -> None:
    clock = Clock()
    jobs = MemoryJobStore(clock)
    pipe: Pipeline = load_pipes(tmp_path).get("default")
    issue = IssueRef(7, "https://github.com/acme/shop/issues/7", "noa")
    new: Job = start(pipe, project="shop", title="Printing fails", text="Page 2 is blank.", issue=issue)
    spec: Job = move(move(new, pipe, "ACCEPT"), pipe, "DONE")
    at_build: Job = move(spec, pipe, "APPROVE", by="noa")  # a person approved the spec
    assert at_build.step == "build"
    job: Job | None = jobs.create(at_build)
    assert job is not None

    github, builder = FakeGitHub(), Builder()
    with serving(tmp_path / "workspaces") as sandbox:
        runs = WorkspaceRuns(sandbox, github, github, Shop(), jobs, public_url="http://127.0.0.1:4747")
        worker = Worker(
            "w1",
            jobs,
            Deployed(),
            AgentLoader(),
            builder,
            {"ANTHROPIC_API_KEY": "k"},
            tmp_path / "snapshots",
            WorkerSettings(),
            clock,
            workspaces=runs,
        )  # type: ignore[arg-type]  # Deployed is the half of AgentStore the worker uses

        assert worker.run_one() is True

        # The default `build` agent had the workspace tools, and the step's rules files (its own user file left out).
        name, text, tools = builder.asked[0]
        assert name == "build" and "write_file" in tools and "run" in tools and "diff" in tools
        assert "## Rules files" in text and "AGENTS.md" in text and "user:" not in text

        # The change is a commit on the job's branch on top of main's, and a draft pull request closes the issue.
        built: Job = jobs.rows[job.id]
        assert (built.step, built.branch, built.head_sha, built.pr_number) == ("gate", "factory/shop-1", "c2", 12)
        assert built.pr_url == "https://github.com/acme/shop/pull/12"
        assert github.tarballs == ["c1"] and github.refs == {"factory/shop-1": "c2"}
        assert github.commits[0][1:] == ("t2", ["c1"]) and github.commits[0][0].startswith("Printing fails")
        assert [(e.path, e.mode) for e in github.trees[0][1]] == [("hello.py", "100644")]
        assert github.blobs["blob1"] == b"print('hello')\n"
        [pull] = github.pulls
        assert (pull["head"], pull["base"], pull["draft"]) == ("factory/shop-1", "main", True)
        assert str(pull["body"]).startswith("Closes #7\n") and "http://127.0.0.1:4747/#/jobs/1" in str(pull["body"])
        assert "OUTCOME" not in str(pull["body"]) and "Added hello.py." in str(pull["body"])

        # The step's answer and the branch's diff are files for the steps that follow; the tokens are on the history.
        files = {f.name: f.body for f in jobs.files(job.id)}
        assert files["build.md"].endswith("OUTCOME: READY") and "+++ b/hello.py" in files["diff.md"]
        last = built.history[-1]
        assert (last.by, last.usage) == ("agent:build", TokenUsage(1200, 300))
        assert "committed c2 to factory/shop-1" in last.reason and "opened draft pull request #12" in last.reason

        # The workspace is gone from the sandbox once the step is over.
        with pytest.raises(SandboxError, match="no workspace"):
            sandbox.tree("job-1-v1-build")

        # A build that says READY and changed no file is BLOCKED, and nothing is committed.
        idle: Job | None = jobs.create(replace(at_build, issue=None))  # made by hand: an issue gives one job
        assert idle is not None
        builder.writes = False
        assert worker.run_one() is True
        blocked: Job = jobs.rows[idle.id]
        assert (blocked.step, blocked.history[-1].reason) == ("escalated", "the build changed no file")
        assert len(github.commits) == 1 and blocked.branch is None
