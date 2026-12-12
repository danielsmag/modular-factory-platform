"""Agents: defaults and drafts, extends, and mfactory-cli eval, with a fake runner so no model is called."""

import os
import uuid
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path
from textwrap import dedent

import pytest

from mfactory_agents import (
    AgentLoader,
    AgentResult,
    AgentSet,
    AgentSpec,
    EvalRunner,
    ToolCall,
    Verdict,
    parse_outcome,
)
from mfactory_agents.evals import CaseResult, Check, EvalReport
from mfactory_agents.store import PostgresAgentStore
from mfactory_cli.__main__ import main
from mfactory_cli.platform import Deployed, DeployOutcome, PlatformError


def write(home: Path, relative: str, text: str) -> None:
    path: Path = home / "agents" / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(dedent(text).lstrip())


class FakeRunner:
    """Answers each input from a table and remembers what it was asked."""

    def __init__(self, answers: dict[str, AgentResult]) -> None:
        self.answers = answers
        self.asked: list[tuple[str, str]] = []

    def run(self, agent: AgentSpec, text: str) -> AgentResult:
        self.asked.append((agent.name, text))
        return self.answers.get(text, AgentResult("fine", "PASS"))


class FakeJudge:
    def judge(self, model: str, case_input: str, answer: str, criterion: str) -> Verdict:
        return Verdict(True, "judged")


class FakeTrajectory:
    def called(self, expected: Sequence[str], calls: Sequence[ToolCall]) -> Verdict:
        names: set[str] = {call.name for call in calls}
        return Verdict(set(expected) <= names, f"called {', '.join(sorted(names)) or 'nothing'}")


class FakePlatform:
    """Remembers what the CLI posted and deployed. ``deployed`` is what the platform says is live."""

    def __init__(self, deployed: dict[str, Deployed] | None = None, down: bool = False) -> None:
        self.reports: list[EvalReport] = []
        self.deploys: list[tuple[str, int | None]] = []
        self._deployed: dict[str, Deployed] = deployed or {}
        self._down = down

    def post_run(self, report: EvalReport) -> int:
        if self._down:
            raise PlatformError("the platform does not answer")
        self.reports.append(report)
        return len(self.reports)

    def deploy(self, name: str, eval_run: int | None) -> DeployOutcome:
        self.deploys.append((name, eval_run))
        return DeployOutcome(len(self.deploys), True, eval_run)

    def deployed(self) -> dict[str, Deployed]:
        if self._down:
            raise PlatformError("the platform does not answer")
        return self._deployed

    def version(self) -> str:
        return "0.22.0"


@pytest.fixture
def home(tmp_path: Path) -> Path:
    (tmp_path / "platform.toml").write_text("schema = 1\n")
    write(
        tmp_path,
        "reviewer/agent.yaml",
        """
        extends: reviewer
        extra_prompt: extra.md
        extra_tools: [lookup_ticket]
        """,
    )
    write(tmp_path, "reviewer/extra.md", "This is a billing service: money arithmetic is high risk.")
    write(
        tmp_path,
        "reviewer/tools.py",
        '''
        def lookup_ticket(ticket_id: str) -> str:
            """The title and body of a ticket."""
            return ticket_id
        ''',
    )
    write(
        tmp_path,
        "reviewer/evals/cases.yaml",
        """
        cases:
          - name: money-change
            input: Review the rounding change.
            expect: { outcome: CHANGES, contains: [Rounding], tools: [lookup_ticket], judge: Explains the risk. }
        """,
    )
    write(
        tmp_path,
        "ticket-triage/agent.yaml",
        """
        description: Sorts a new ticket.
        model: anthropic:claude-opus-5-5
        prompt: prompt.md
        outcomes: [ACCEPT, REJECT]
        """,
    )
    write(tmp_path, "ticket-triage/prompt.md", "Sort the ticket.")
    write(
        tmp_path,
        "ticket-triage/evals/cases.yaml",
        """
        cases:
          - name: takes-a-clear-ticket
            input: Printing fails on page 2.
            expect: { outcome: ACCEPT }
        """,
    )
    return tmp_path


def test_eval_runs_the_default_cases_with_the_homes_and_exits_1_under_the_pass_rate(
    home: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    agents: AgentSet = AgentLoader().load(home)
    assert agents.problems == ()
    reviewer: AgentSpec = agents.get("reviewer")
    assert (reviewer.kind, reviewer.extends, reviewer.tools) == ("extends", "reviewer", ("lookup_ticket",))
    assert reviewer.prompt.endswith("money arithmetic is high risk.") and reviewer.base_prompt in reviewer.prompt
    assert [case.name for case in reviewer.cases][-1] == "money-change"
    assert len(reviewer.cases) == 4  # the default's three and the home's one
    assert agents.get("ticket-triage").kind == "custom" and agents.get("intake").kind == "default"

    runner = FakeRunner(
        {"Review the rounding change.": AgentResult("Rounding is risky", "CHANGES", (ToolCall("lookup_ticket"),))}
    )
    evaluator = EvalRunner(runner, FakeJudge(), FakeTrajectory())
    env: dict[str, str] = {"MFACTORY_HOME": str(home)}
    platform = FakePlatform()

    # The fake says PASS to everything else: the default's three cases are one pass and two fails, then
    # the home's case passes: 2 of 4, under the default's pass_rate of 0.8.
    assert main(["eval", "reviewer"], env=env, evaluator=evaluator, api=platform) == 1
    shown: str = capsys.readouterr().out
    assert [name for name, _ in runner.asked].count("reviewer") == 4
    assert "FAIL  asks-for-a-test" in shown and "outcome: ended with PASS, expected CHANGES" in shown
    assert "PASS  money-change" in shown
    assert "reviewer: 2/4 passed (50%), FAILED, it needs 80%" in shown
    assert [(r.agent, r.passed, r.total) for r in platform.reports] == [
        ("reviewer", 2, 4)
    ]  # reported even when failing

    runner = FakeRunner({"Printing fails on page 2.": AgentResult("Yes.", "ACCEPT")})
    evaluator = EvalRunner(runner, FakeJudge(), FakeTrajectory())
    assert main(["eval", "ticket-triage"], env=env, evaluator=evaluator, api=platform) == 0
    assert "ticket-triage: 1/1 passed (100%), ok" in capsys.readouterr().out
    assert len(platform.reports) == 2

    # A platform that is not running is a warning, not a failure; --no-report does not ask it at all.
    assert main(["eval", "ticket-triage"], env=env, evaluator=evaluator, api=FakePlatform(down=True)) == 0
    assert "warning: ticket-triage's results were not reported" in capsys.readouterr().err
    assert main(["eval", "ticket-triage", "--no-report"], env=env, evaluator=evaluator, api=platform) == 0
    assert len(platform.reports) == 2


def test_deploy_runs_the_evals_first_and_deploys_only_when_they_pass(
    home: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    env: dict[str, str] = {"MFACTORY_HOME": str(home)}
    triage: AgentSpec = AgentLoader().load(home).get("ticket-triage")
    good = EvalRunner(
        FakeRunner({"Printing fails on page 2.": AgentResult("Yes.", "ACCEPT")}), FakeJudge(), FakeTrajectory()
    )
    bad = EvalRunner(FakeRunner({}), FakeJudge(), FakeTrajectory())  # answers PASS, which is not ACCEPT

    platform = FakePlatform()
    assert main(["agents", "deploy", "ticket-triage"], env=env, evaluator=bad, api=platform) == 1
    assert platform.deploys == [] and len(platform.reports) == 1  # not deployed, but the failed run is kept
    assert "was not deployed: its evals did not pass" in capsys.readouterr().out

    assert main(["agents", "deploy", "ticket-triage"], env=env, evaluator=good, api=platform) == 0
    assert platform.deploys == [("ticket-triage", 2)]  # with the id of the run that passed
    assert "ticket-triage deployed as v1, eval run 2" in capsys.readouterr().out

    assert main(["agents", "deploy", "ticket-triage", "--skip-evals"], env=env, evaluator=bad, api=platform) == 0
    assert platform.deploys[-1] == ("ticket-triage", None)

    # Already deployed as it is: nothing is run, nothing is stored.
    live = FakePlatform({"ticket-triage": Deployed(3, triage.content_hash)})
    assert main(["agents", "deploy", "ticket-triage"], env=env, evaluator=bad, api=live) == 0
    assert live.deploys == [] and live.reports == []
    assert "already deployed as v3: nothing changed" in capsys.readouterr().out

    # A CLI and a platform on different releases may hash an agent that extends a default differently.
    assert "warning" not in capsys.readouterr().err  # a checkout has no release version to compare
    monkeypatch.setattr("mfactory_cli.__main__.installed_version", lambda: "0.23.0")
    assert main(["agents", "deploy", "ticket-triage", "--skip-evals"], env=env, evaluator=bad, api=platform) == 0
    assert "mfactory-cli is 0.23.0 but the platform is 0.22.0" in capsys.readouterr().err
    monkeypatch.setattr("mfactory_cli.__main__.installed_version", lambda: "0.22.0")
    assert main(["agents", "deploy", "ticket-triage", "--skip-evals"], env=env, evaluator=bad, api=platform) == 0
    assert "warning" not in capsys.readouterr().err

    assert main(["agents", "deploy", "intake"], env=env, evaluator=good, api=platform) == 1  # a default
    assert main(["agents", "deploy", "ticket-triage"], env=env, evaluator=good, api=FakePlatform(down=True)) == 1


@pytest.mark.skipif(not os.environ.get("MFACTORY_TEST_DATABASE_URL"), reason="set MFACTORY_TEST_DATABASE_URL to run")
def test_the_postgres_store_numbers_deployments_per_agent_and_keeps_runs() -> None:
    store = PostgresAgentStore(os.environ["MFACTORY_TEST_DATABASE_URL"])
    name: str = f"test-{uuid.uuid4().hex[:8]}"  # a fresh name: the database may hold other runs
    case = CaseResult("a", (Check("outcome", True, "ok"),), "answer", "PASS", (ToolCall("t", {"k": 1}),), 0.5)
    summary = store.save_run(EvalReport(name, "h1", "m", (case,), 1.0, datetime.now(UTC), 1.0), "cli")
    stored = store.run(summary.id)
    assert stored is not None and stored.results == (case,) and stored.summary.ok
    assert store.latest_runs()[name].id == summary.id

    first = store.deploy(name, "h1", {"model": "m"}, {"agent.yaml": "x: 1"}, summary.id)
    second = store.deploy(name, "h2", {"model": "m"}, {}, None)
    assert (first.version, second.version) == (1, 2) and first.files == {"agent.yaml": "x: 1"}
    assert [d.version for d in store.deployments(name)] == [2, 1]
    assert store.latest_deployments()[name].content_hash == "h2"


def test_extends_and_tool_mistakes_are_problems_and_the_other_agents_still_load(tmp_path: Path) -> None:
    write(tmp_path, "intake/agent.yaml", "description: no extends\nmodel: anthropic:claude-opus-5-5\nprompt: p.md\n")
    write(tmp_path, "intake/p.md", "hi")
    write(tmp_path, "nothing/agent.yaml", "extends: not-a-default\n")
    write(tmp_path, "adds/agent.yaml", "model: anthropic:claude-opus-5-5\nprompt: p.md\nextra_tools: [x]\n")
    write(tmp_path, "adds/p.md", "hi")
    write(tmp_path, "adds/tools.py", 'def x() -> None:\n    """Does x."""\n')
    write(tmp_path, "tools/agent.yaml", "extends: reviewer\nextra_tools: [missing]\n")
    write(tmp_path, "tools/tools.py", "def other() -> None:\n    pass\n")
    write(tmp_path, "_example/agent.yaml", "not: valid\n")  # skipped: the name starts with _
    write(tmp_path, "fine/agent.yaml", "model: anthropic:claude-opus-5-5\nprompt: p.md\n")
    write(tmp_path, "fine/p.md", "hi")

    agents: AgentSet = AgentLoader().load(tmp_path)

    said: dict[str, str] = {problem.agent: problem.message for problem in agents.problems}
    assert set(said) == {"intake", "nothing", "adds", "tools"}
    assert "Add `extends: intake`" in said["intake"]
    assert 'extends "not-a-default"' in said["nothing"]
    assert "extra_tools adds to a default agent" in said["adds"]
    assert 'tool "missing" is not a function' in said["tools"]
    assert set(agents.agents) == {"fine", "reviewer"}  # intake was taken by the broken draft, not left to the default


def test_the_outcome_is_the_word_on_the_last_line() -> None:
    assert parse_outcome("Looks fine.\n**OUTCOME: PASS**\n", ("PASS", "CHANGES")) == "PASS"
    assert parse_outcome("OUTCOME: PASS\nbut wait, more text", ("PASS",)) is None
    assert parse_outcome("OUTCOME: MAYBE", ("PASS", "CHANGES")) is None
