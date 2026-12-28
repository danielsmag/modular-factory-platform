"""Running an agent's eval cases and scoring the answers.

LangGraph only runs the agent. This module loops over the cases, makes the ``outcome`` and ``contains``
checks itself, asks a ``TrajectoryChecker`` whether the tools were called and a ``Judge`` whether the
answer meets a sentence, then computes the pass rate. The two checkers are protocols so the libraries
behind them (``scorers.py``) are imported in one place and a test can pass fakes.
"""

import time
from collections.abc import Callable, Sequence
from contextlib import AbstractContextManager, nullcontext
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Final, Literal, Protocol

from mfactory_agents.model import AgentSpec, EvalCase
from mfactory_agents.runner import AgentResult, AgentRunner, AgentTool, ToolCall

type CheckKind = Literal["run", "outcome", "contains", "tools", "judge"]

_TOLERANCE: Final = 1e-9


def passes(passed: int, total: int, required: float) -> bool:
    """True when ``passed`` of ``total`` cases reaches the ``required`` share. No cases is never a pass."""
    return total > 0 and passed / total >= required - _TOLERANCE


@dataclass(frozen=True, slots=True)
class Verdict:
    passed: bool
    reason: str = ""


class Judge(Protocol):
    """Decides whether an answer meets a criterion written in a sentence."""

    def judge(self, model: str, case_input: str, answer: str, criterion: str) -> Verdict: ...


class TrajectoryChecker(Protocol):
    """Decides whether a run called the tools a case expects."""

    def called(self, expected: Sequence[str], calls: Sequence[ToolCall]) -> Verdict: ...


@dataclass(frozen=True, slots=True)
class Check:
    kind: CheckKind
    passed: bool
    detail: str
    """Why it passed or failed, in a sentence."""


@dataclass(frozen=True, slots=True)
class CaseResult:
    name: str
    checks: tuple[Check, ...]
    text: str
    """The agent's answer. Empty when the run itself failed."""
    outcome: str | None
    tool_calls: tuple[ToolCall, ...]
    seconds: float

    @property
    def passed(self) -> bool:
        return all(check.passed for check in self.checks)


@dataclass(frozen=True, slots=True)
class EvalReport:
    agent: str
    content_hash: str
    """Of the agent that was run, so a later deployment can say which draft was tested."""
    model: str
    results: tuple[CaseResult, ...]
    required_rate: float
    started_at: datetime
    seconds: float

    @property
    def total(self) -> int:
        return len(self.results)

    @property
    def passed(self) -> int:
        return sum(1 for result in self.results if result.passed)

    @property
    def pass_rate(self) -> float:
        return self.passed / self.total if self.total else 0.0

    @property
    def ok(self) -> bool:
        """True when the share of passing cases reaches the agent's ``pass_rate``."""
        return passes(self.passed, self.total, self.required_rate)


class EvalRunner:
    """Runs every case of an agent through an ``AgentRunner`` and scores what comes back."""

    def __init__(
        self,
        runner: AgentRunner,
        judge: Judge,
        trajectory: TrajectoryChecker,
        tools: Callable[[AgentSpec], AbstractContextManager[Sequence[AgentTool]]] = lambda agent: nullcontext(()),
    ) -> None:
        """``tools`` opens the tools of an agent's connections for one case."""
        self._tools = tools
        self._runner = runner
        self._judge = judge
        self._trajectory = trajectory

    def evaluate(self, agent: AgentSpec, progress: Callable[[CaseResult], None] | None = None) -> EvalReport:
        """Run the agent's cases one after another. ``progress`` gets each result as it finishes."""
        started: datetime = datetime.now(UTC)
        began: float = time.perf_counter()
        results: list[CaseResult] = []
        for case in agent.cases:
            result: CaseResult = self._case(agent, case)
            results.append(result)
            if progress is not None:
                progress(result)
        return EvalReport(
            agent=agent.name,
            content_hash=agent.content_hash,
            model=agent.model,
            results=tuple(results),
            required_rate=agent.pass_rate,
            started_at=started,
            seconds=time.perf_counter() - began,
        )

    def _case(self, agent: AgentSpec, case: EvalCase) -> CaseResult:
        began: float = time.perf_counter()
        try:
            with self._tools(agent) as tools:
                run: AgentResult = self._runner.run(agent, case.input, tools)
        except Exception as e:  # a model, network or tool failure fails this case, not the whole eval
            failed: Check = Check("run", False, f"the run failed: {type(e).__name__}: {e}")
            return CaseResult(case.name, (failed,), "", None, (), time.perf_counter() - began)
        checks: list[Check] = []
        expect = case.expect
        if expect.outcome is not None:
            same: bool = run.outcome == expect.outcome
            checks.append(
                Check("outcome", same, f"ended with {run.outcome or 'no outcome'}, expected {expect.outcome}")
            )
        if expect.contains:
            lowered: str = run.text.lower()
            absent: list[str] = [word for word in expect.contains if word.lower() not in lowered]
            checks.append(
                Check(
                    "contains",
                    not absent,
                    f"missing from the answer: {', '.join(absent)}" if absent else "every word is there",
                )
            )
        if expect.tools:
            verdict: Verdict = self._guarded(lambda: self._trajectory.called(expect.tools, run.tool_calls))
            checks.append(Check("tools", verdict.passed, verdict.reason))
        if expect.judge is not None:
            criterion: str = expect.judge
            verdict = self._guarded(lambda: self._judge.judge(agent.model, case.input, run.text, criterion))
            checks.append(Check("judge", verdict.passed, verdict.reason))
        return CaseResult(case.name, tuple(checks), run.text, run.outcome, run.tool_calls, time.perf_counter() - began)

    @staticmethod
    def _guarded(score: Callable[[], Verdict]) -> Verdict:
        try:
            return score()
        except Exception as e:  # a scorer that cannot answer fails its check with the reason
            return Verdict(False, f"the check could not run: {type(e).__name__}: {e}")
