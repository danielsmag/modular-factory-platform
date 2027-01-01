"""What the commands print. Plain text, no colour: it reads the same in a terminal, a log and CI."""

from collections.abc import Mapping, Sequence

from mfactory_agents import AgentSet, AgentSpec, AgentStatus, CaseResult, EvalReport, status_of
from mfactory_agents.runner import system_prompt
from mfactory_cli.platform import Deployed


def _columns(header: Sequence[str], rows: Sequence[Sequence[str]]) -> list[str]:
    """Left-aligned columns, two spaces apart, with no trailing spaces."""
    table: list[Sequence[str]] = [header, *rows]
    widths: list[int] = [max(len(row[index]) for row in table) for index in range(len(header))]
    return ["  ".join(cell.ljust(width) for cell, width in zip(row, widths, strict=True)).rstrip() for row in table]


def kind_label(agent: AgentSpec) -> str:
    return f"extends {agent.extends}" if agent.kind == "extends" else agent.kind


def _model_label(agent: AgentSpec) -> str:
    """The model, or for a remote agent the connection it is reached by."""
    return f"a2a:{agent.a2a}" if agent.a2a else agent.model


def _limits(agent: AgentSpec) -> list[tuple[str, str]]:
    """The facts an agent only has when it sets them: its workspace, its key's connection, and its caps."""
    facts: list[tuple[str, str]] = []
    if agent.workspace != "none":
        facts.append(("workspace", agent.workspace))
    if agent.key:
        facts.append(("key", f"connection {agent.key}"))
    for name, use in agent.connections.items():
        facts.append(("uses", f"connection {name}: {use if use == 'read' else ', '.join(use)}"))
    if agent.timeout_minutes:
        facts.append(("timeout", f"{agent.timeout_minutes} minutes"))
    if agent.max_tokens_total:
        facts.append(("max tokens", f"{agent.max_tokens_total:,}"))
    return facts


_STATUS_WORDS: dict[AgentStatus, str] = {
    "live": "live",
    "changed": "changed since deploy",
    "not-deployed": "not deployed",
}


def agents_list(agents: AgentSet, deployed: Mapping[str, Deployed] | None = None) -> str:
    """Every agent in a table, then every problem. With ``deployed`` (what the platform answered): what is live."""
    header: list[str] = ["NAME", "KIND", "MODEL", "TOOLS", "EVALS"]
    rows: list[list[str]] = []
    for name, agent in sorted(agents.agents.items()):
        row: list[str] = [name, kind_label(agent), _model_label(agent), str(len(agent.tools)), str(len(agent.cases))]
        if deployed is not None:
            known: Deployed | None = deployed.get(name)
            row += [
                "built-in" if agent.kind == "default" else f"v{known.version}" if known else "-",
                _STATUS_WORDS[status_of(agent, known.content_hash if known else None)],
            ]
        rows.append(row)
    if deployed is not None:
        header += ["DEPLOYED", "STATUS"]
    lines: list[str] = _columns(header, rows) if rows else ["No agents."]
    if agents.problems:
        lines += ["", "Problems:", *(f"  {problem}" for problem in agents.problems)]
    return "\n".join(lines)


def agent_detail(agent: AgentSpec) -> str:
    """One agent after ``extends`` is merged: its settings, then the prompt the model is given."""
    facts: list[tuple[str, str]] = [
        ("kind", kind_label(agent)),
        ("description", agent.description or "none"),
        ("model", _model_label(agent)),
        ("outcomes", ", ".join(agent.outcomes) or "none"),
        ("tools", ", ".join(agent.tools) or "none"),
        ("max steps", str(agent.max_steps)),
        *_limits(agent),
        ("eval cases", f"{len(agent.cases)}, passing at {agent.pass_rate:.0%}"),
        ("source", agent.source),
        ("content hash", agent.content_hash[:12]),
    ]
    lines: list[str] = [agent.name, *(f"  {label + ':':<14}{value}" for label, value in facts), ""]
    if agent.a2a:
        lines += ["It runs elsewhere: the platform sends it the step's input and takes its answer."]
        return "\n".join(lines)
    if agent.extra_prompt:
        lines += [
            "--- prompt, from the default ---",
            agent.base_prompt,
            "",
            "--- prompt, added by this agent ---",
            agent.extra_prompt,
        ]
    else:
        lines += ["--- prompt ---", agent.base_prompt]
    added: str = system_prompt(agent).removeprefix(agent.prompt).strip()
    if added:
        lines += ["", "--- added when it runs ---", added]
    return "\n".join(lines)


def case_lines(result: CaseResult) -> list[str]:
    """One line for a case, and under a failing case each check that failed and why."""
    lines: list[str] = [f"  {'PASS' if result.passed else 'FAIL'}  {result.name}  ({result.seconds:.1f}s)"]
    if not result.passed:
        lines += [f"        {check.kind}: {check.detail}" for check in result.checks if not check.passed]
    return lines


def report_line(report: EvalReport) -> str:
    """The result of one agent's eval, on one line."""
    if report.total == 0:
        return f"{report.agent}: no eval cases"
    verdict: str = "ok" if report.ok else f"FAILED, it needs {report.required_rate:.0%}"
    passed: str = f"{report.passed}/{report.total} passed ({report.pass_rate:.0%})"
    return f"{report.agent}: {passed}, {verdict}. {report.seconds:.1f}s"
