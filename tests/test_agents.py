"""Agents: defaults and drafts, extends, and mfactory-cli eval, with a fake runner so no model is called."""

import hashlib
import json
import re
from collections.abc import Sequence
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
from mfactory_agents.evals import EvalReport
from mfactory_agents.policies import read_policies
from mfactory_cli.__main__ import main
from mfactory_core.init import run as run_init
from mfactory_core.pipes import load_pipes
from mfactory_core.projects import load_projects


def write(home: Path, relative: str, text: str) -> None:
    path: Path = home / "agents" / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(dedent(text).lstrip())


class FakeRunner:
    """Answers each input from a table and remembers what it was asked."""

    def __init__(self, answers: dict[str, AgentResult]) -> None:
        self.answers = answers
        self.asked: list[tuple[str, str]] = []

    def run(self, agent: AgentSpec, text: str, tools: object = ()) -> AgentResult:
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
    """Takes the reports the CLI posts, so no test reaches a platform that may be running on this machine."""

    def __init__(self) -> None:
        self.reports: list[EvalReport] = []

    def post_run(self, report: EvalReport) -> int:
        self.reports.append(report)
        return len(self.reports)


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

    runner = FakeRunner({"Printing fails on page 2.": AgentResult("Yes.", "ACCEPT")})
    evaluator = EvalRunner(runner, FakeJudge(), FakeTrajectory())
    assert main(["eval", "ticket-triage"], env=env, evaluator=evaluator, api=platform) == 0
    assert "ticket-triage: 1/1 passed (100%), ok" in capsys.readouterr().out
    reported = [(r.agent, r.passed, r.total) for r in platform.reports]
    assert reported == [("reviewer", 2, 4), ("ticket-triage", 1, 1)]  # each run is posted, a failing one too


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
    # intake: taken by the broken draft, not the default
    assert set(agents.agents) == {"approve", "build", "fine", "pick-teams", "planner", "read-reply", "reviewer", "spec"}


def test_the_outcome_is_the_word_on_the_last_line() -> None:
    assert parse_outcome("Looks fine.\n**OUTCOME: PASS**\n", ("PASS", "CHANGES")) == "PASS"
    assert parse_outcome("OUTCOME: PASS\nbut wait, more text", ("PASS",)) is None
    assert parse_outcome("OUTCOME: MAYBE", ("PASS", "CHANGES")) is None


def test_a_skills_update_keeps_what_the_user_changed(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (tmp_path / "platform.toml").write_text("schema = 1\n", encoding="utf-8")
    env: dict[str, str] = {"MFACTORY_HOME": str(tmp_path)}
    assert main(["skills", "install", "--home", "--tool", "claude", "--tool", "codex"], env=env) == 0
    assert "claude mcp add" in capsys.readouterr().out
    ask, jobs = (tmp_path / ".claude/skills" / name / "SKILL.md" for name in ("mfactory-ask", "mfactory-jobs"))
    assert (tmp_path / ".agents/skills/mfactory-ask/SKILL.md").read_text() == ask.read_text()

    # The jobs skill as an older release wrote it, and the ask skill as the user edited it.
    shipped: str = jobs.read_text()
    jobs.write_text("old")
    manifest: Path = tmp_path / ".claude/skills/.mfactory-skills.json"
    written = json.loads(manifest.read_text())
    written["files"]["mfactory-jobs/SKILL.md"] = hashlib.sha256(b"old").hexdigest()
    manifest.write_text(json.dumps(written))
    ask.write_text("mine")

    assert main(["skills", "update", "--home"], env=env) == 1
    assert "changed by you, kept  mfactory-ask/SKILL.md" in capsys.readouterr().out
    assert ask.read_text() == "mine" and jobs.read_text() == shipped
    assert main(["skills", "update", "--home", "--force"], env=env) == 0
    assert ask.read_text() != "mine"


def test_a_new_home_has_the_skills_and_the_files_they_show_load(tmp_path: Path) -> None:
    run_init({"MFACTORY_HOME": str(tmp_path)})
    shown: list[str] = []
    for skill in (tmp_path / ".claude/skills").rglob("*.md"):
        for path, text in re.findall(r"(?ms)^```\w+\n# (\S+/\S+)\n(.*?)^```", skill.read_text()):
            write(tmp_path, f"../{path}", text)
            shown.append(path)
    (tmp_path / "agents/reviewer/extra.md").write_text("Ask for a test.")
    (tmp_path / "agents/ticket-triage/prompt.md").write_text("Sort the ticket.")

    agents: AgentSet = AgentLoader().load(tmp_path)
    assert not agents.problems and {"reviewer", "ticket-triage"} <= set(agents.agents)
    pipes = load_pipes(tmp_path)
    assert not pipes.problems and {"small-fix", "triage"} <= set(pipes.pipelines)
    projects = load_projects(tmp_path)
    assert not projects.problems and len(shown) == 8
    policies, problems = read_policies(tmp_path)
    assert not problems and len(policies) == 2
