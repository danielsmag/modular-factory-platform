"""The two scorers an eval can ask for, over open-source libraries: ``openevals`` and ``agentevals``.

Adapters for the ``Judge`` and ``TrajectoryChecker`` protocols. No LangSmith account is involved: both
libraries score locally, and the judge calls the model the agent uses with the same environment key.
Needs ``mfactory-agents[run]``.
"""

from collections.abc import Callable, Sequence
from typing import Any, Final

from agentevals.trajectory.match import create_trajectory_match_evaluator
from langchain_core.messages import AIMessage
from openevals.llm import create_llm_as_judge

from mfactory_agents.evals import Verdict
from mfactory_agents.runner import ToolCall

JUDGE_PROMPT: Final = """You grade the answer of an AI agent against one criterion.

<question>
{inputs}
</question>

<answer>
{outputs}
</answer>

Criterion: {criterion}

Say true only if the answer clearly meets the criterion. Say false if it does not, or if you cannot tell."""


class OpenEvalsJudge:
    """Judge: openevals' LLM-as-judge scorer. One scorer per model, made the first time that model is used."""

    def __init__(self) -> None:
        self._scorers: dict[str, Callable[..., Any]] = {}

    def judge(self, model: str, case_input: str, answer: str, criterion: str) -> Verdict:
        if model not in self._scorers:
            self._scorers[model] = create_llm_as_judge(prompt=JUDGE_PROMPT, model=model, feedback_key="criterion")
        result: dict[str, Any] = self._scorers[model](inputs=case_input, outputs=answer, criterion=criterion)
        return Verdict(bool(result["score"]), str(result.get("comment") or ""))


class AgentEvalsTrajectory:
    """TrajectoryChecker: agentevals' trajectory match, in ``superset`` mode with the arguments ignored.

    The run passes when it called every expected tool, in any order and with any arguments.
    """

    def __init__(self) -> None:
        self._match = create_trajectory_match_evaluator(trajectory_match_mode="superset", tool_args_match_mode="ignore")

    def called(self, expected: Sequence[str], calls: Sequence[ToolCall]) -> Verdict:
        output: list[AIMessage] = [
            AIMessage("", tool_calls=[{"name": call.name, "args": dict(call.args), "id": f"call_{index}"}])
            for index, call in enumerate(calls)
        ]
        reference: list[AIMessage] = [
            AIMessage("", tool_calls=[{"name": name, "args": {}, "id": f"expected_{index}"}])
            for index, name in enumerate(expected)
        ]
        result: dict[str, Any] = self._match(outputs=output, reference_outputs=reference)
        made: str = ", ".join(call.name for call in calls) or "none"
        if result["score"]:
            return Verdict(True, f"called {', '.join(expected)}")
        return Verdict(False, f"expected calls to {', '.join(expected)}. It called: {made}")
