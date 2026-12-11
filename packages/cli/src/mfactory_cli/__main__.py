"""``mfactory-cli``: the command line for agents.

    mfactory-cli agents list
    mfactory-cli agents show reviewer
    mfactory-cli eval reviewer          run one agent's eval cases
    mfactory-cli eval --changed         only agents with uncommitted changes in their folder
    mfactory-cli eval                   every agent that has cases

``eval`` exits 1 when an agent is under its ``pass_rate``, so it works as a CI step. ``main`` is the
composition root: it finds the home, builds the loader and, for ``eval``, the runner and scorers, and
hands them to the commands. A test passes an ``EvalRunner`` built from fakes.
"""

import argparse
import os
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path

from mfactory_agents import (
    AgentError,
    AgentLoader,
    AgentSet,
    AgentSpec,
    CaseResult,
    EvalReport,
    EvalRunner,
    missing_keys,
)
from mfactory_cli.changed import changed_agent_names
from mfactory_cli.render import agent_detail, agents_list, case_lines, report_line
from mfactory_core.errors import FactoryError
from mfactory_core.home import find_home

PROG = "mfactory-cli"


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog=PROG, description="List agents and run their evals.")
    commands = parser.add_subparsers(dest="command", required=True, metavar="command")

    agents = commands.add_parser("agents", help="list agents, or show one").add_subparsers(
        dest="action", required=True, metavar="action"
    )
    agents.add_parser("list", help="the default agents and the home's, with any problems")
    show = agents.add_parser("show", help="one agent after `extends` is merged: its settings and full prompt")
    show.add_argument("name")

    run = commands.add_parser("eval", help="run eval cases; exits 1 when an agent is under its pass_rate")
    run.add_argument("names", nargs="*", metavar="name", help="the agents to run. Without any: every agent")
    run.add_argument("--changed", action="store_true", help="only agents with uncommitted changes in agents/")
    return parser


def _real_evaluator() -> EvalRunner:
    """The runner and scorers that call a model. Imported here: LangGraph is slow to import, and ``list`` needs none."""
    from mfactory_agents.langgraph_runner import LangGraphRunner
    from mfactory_agents.scorers import AgentEvalsTrajectory, OpenEvalsJudge

    return EvalRunner(LangGraphRunner(), OpenEvalsJudge(), AgentEvalsTrajectory())


def _show_progress(result: CaseResult) -> None:
    print("\n".join(case_lines(result)), flush=True)


def _selected(args: argparse.Namespace, agents: AgentSet, home: Path) -> list[str]:
    """The agents to evaluate: those named, those changed, or every agent."""
    if args.names:
        return list(dict.fromkeys(args.names))
    if args.changed:
        known: set[str] = set(agents.agents) | {problem.agent for problem in agents.problems}
        return [name for name in changed_agent_names(home) if name in known]
    return list(agents.agents)


def _evaluator(given: EvalRunner | None, agents: Sequence[AgentSpec], env: Mapping[str, str]) -> EvalRunner:
    """The ``EvalRunner`` to use: the one passed in, else one that calls a model, if the keys are there."""
    if given is not None:
        return given
    absent: list[str] = missing_keys(agents, env)
    if absent:
        raise AgentError(f"{', '.join(absent)} is not set. Put it in the home's .env, or export it")
    return _real_evaluator()


def _eval(
    args: argparse.Namespace, agents: AgentSet, home: Path, env: Mapping[str, str], given: EvalRunner | None
) -> int:
    names: list[str] = _selected(args, agents, home)
    if not names:
        print("No agent has changed." if args.changed else "No agents.")
        return 0
    chosen: list[AgentSpec] = [agents.get(name) for name in names]
    without: list[AgentSpec] = [agent for agent in chosen if not agent.cases]
    for agent in without:
        print(f"{agent.name}: no eval cases{'' if args.names else ', skipped'}")
    reports: list[EvalReport] = []
    runnable: list[AgentSpec] = [agent for agent in chosen if agent.cases]
    if runnable:
        evaluator: EvalRunner = _evaluator(given, runnable, env)
        for agent in runnable:
            print(f"{agent.name}  {agent.model}  {len(agent.cases)} cases", flush=True)
            reports.append(evaluator.evaluate(agent, _show_progress))
            print(report_line(reports[-1]), flush=True)
    asked_for_nothing_to_run: bool = bool(args.names) and bool(without)
    broken: bool = not args.names and not args.changed and bool(agents.problems)
    if broken:
        print(
            "\nNot evaluated, because they have problems:", *(f"  {problem}" for problem in agents.problems), sep="\n"
        )
    return 1 if broken or asked_for_nothing_to_run or any(not report.ok for report in reports) else 0


def main(
    argv: Sequence[str] | None = None,
    *,
    env: Mapping[str, str] | None = None,
    cwd: Path | None = None,
    evaluator: EvalRunner | None = None,
) -> int:
    args = _parser().parse_args(argv)
    environment: Mapping[str, str] = os.environ if env is None else env
    try:
        home: Path = find_home(cwd or Path.cwd(), environment)
        agents: AgentSet = AgentLoader().load(home)
        if args.command == "eval":
            return _eval(args, agents, home, environment, evaluator)
        if args.action == "show":
            print(agent_detail(agents.get(args.name)))
            return 0
        print(agents_list(agents))
        return 1 if agents.problems else 0
    except FactoryError as e:
        print(f"Error: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
