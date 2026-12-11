"""An eval report as JSON: what the CLI posts to the platform and the platform stores and returns.

``report_to_dict`` and ``report_from_dict`` are the one place that knows the shape. The derived numbers
(``passed``, ``total``, ``pass_rate``, ``ok``) are written for readers and ignored on the way back in:
they are worked out again from the cases, so a client cannot claim a pass it did not get.
"""

from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from typing import Any, Final, cast

from mfactory_agents.evals import CaseResult, Check, CheckKind, EvalReport
from mfactory_agents.model import AgentError
from mfactory_agents.runner import ToolCall

_KINDS: Final[frozenset[str]] = frozenset({"run", "outcome", "contains", "tools", "judge"})


def result_to_dict(result: CaseResult) -> dict[str, Any]:
    return {
        "name": result.name,
        "passed": result.passed,
        "checks": [{"kind": c.kind, "passed": c.passed, "detail": c.detail} for c in result.checks],
        "text": result.text,
        "outcome": result.outcome,
        "tool_calls": [{"name": call.name, "args": dict(call.args)} for call in result.tool_calls],
        "seconds": result.seconds,
    }


def _check_kind(value: object) -> CheckKind:
    if value not in _KINDS:
        raise ValueError(f'"{value}" is not a kind of check')
    return cast(CheckKind, value)


def result_from_dict(data: Mapping[str, Any]) -> CaseResult:
    return CaseResult(
        name=str(data["name"]),
        checks=tuple(Check(_check_kind(c["kind"]), bool(c["passed"]), str(c["detail"])) for c in data["checks"]),
        text=str(data["text"]),
        outcome=None if data["outcome"] is None else str(data["outcome"]),
        tool_calls=tuple(ToolCall(str(call["name"]), dict(call["args"])) for call in data["tool_calls"]),
        seconds=float(data["seconds"]),
    )


def results_to_json(results: Sequence[CaseResult]) -> list[dict[str, Any]]:
    """The cases alone, as the platform's database keeps them."""
    return [result_to_dict(result) for result in results]


def results_from_json(cases: Sequence[Mapping[str, Any]]) -> tuple[CaseResult, ...]:
    return tuple(result_from_dict(case) for case in cases)


def report_to_dict(report: EvalReport) -> dict[str, Any]:
    return {
        "agent": report.agent,
        "content_hash": report.content_hash,
        "model": report.model,
        "required_rate": report.required_rate,
        "started_at": report.started_at.isoformat(),
        "seconds": report.seconds,
        "passed": report.passed,
        "total": report.total,
        "pass_rate": report.pass_rate,
        "ok": report.ok,
        "cases": results_to_json(report.results),
    }


def report_from_dict(data: object) -> EvalReport:
    """The report ``data`` describes. Raises AgentError when it is not one."""
    try:
        if not isinstance(data, Mapping):
            raise TypeError("it must be an object")
        started: datetime = datetime.fromisoformat(str(data["started_at"]))
        return EvalReport(
            agent=str(data["agent"]),
            content_hash=str(data["content_hash"]),
            model=str(data["model"]),
            results=results_from_json(data["cases"]),
            required_rate=float(data["required_rate"]),
            started_at=started if started.tzinfo else started.replace(tzinfo=UTC),
            seconds=float(data["seconds"]),
        )
    except (KeyError, TypeError, ValueError, AttributeError) as e:
        raise AgentError(f"not an eval run: {type(e).__name__}: {e}") from None
