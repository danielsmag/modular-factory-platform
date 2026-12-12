"""``mfactory-cli``: the command line for agents.

    mfactory-cli agents list
    mfactory-cli agents show reviewer
    mfactory-cli eval reviewer          run one agent's eval cases
    mfactory-cli eval --changed         only agents with uncommitted changes in their folder
    mfactory-cli eval                   every agent that has cases
    mfactory-cli agents deploy reviewer run its evals, then deploy it if they pass

``eval`` and ``agents deploy`` exit 1 when an agent is under its ``pass_rate``, so both work as a CI step.
``eval`` posts each report to the running platform when it answers, and ``deploy`` asks the platform to
store the draft as the agent's next version. ``main`` is the composition root: it finds the home and
builds the loader, the platform client and, for evals, the runner and scorers, and hands them to the
commands. A test passes an ``EvalRunner`` built from fakes and a fake platform.
"""

import argparse
import os
import sys
from collections.abc import Mapping, Sequence
from importlib.metadata import PackageNotFoundError, version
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
from mfactory_cli.platform import (
    DEFAULT_URL,
    URL_ENV,
    Deployed,
    HttpPlatformApi,
    PlatformApi,
    PlatformError,
    version_warning,
)
from mfactory_cli.render import agent_detail, agents_list, case_lines, report_line
from mfactory_core.errors import FactoryError
from mfactory_core.home import find_home

PROG = "mfactory-cli"


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog=PROG, description="List agents and run their evals.")
    commands = parser.add_subparsers(dest="command", required=True, metavar="command")

    agents = commands.add_parser("agents", help="list, show or deploy agents").add_subparsers(
        dest="action", required=True, metavar="action"
    )
    agents.add_parser("list", help="the default agents and the home's, with any problems")
    show = agents.add_parser("show", help="one agent after `extends` is merged: its settings and full prompt")
    show.add_argument("name")
    deploy = agents.add_parser("deploy", help="run an agent's evals, then deploy it to the platform if they pass")
    deploy.add_argument("name")
    deploy.add_argument("--skip-evals", action="store_true", help="deploy without running the evals")

    run = commands.add_parser("eval", help="run eval cases; exits 1 when an agent is under its pass_rate")
    run.add_argument("names", nargs="*", metavar="name", help="the agents to run. Without any: every agent")
    run.add_argument("--changed", action="store_true", help="only agents with uncommitted changes in agents/")
    run.add_argument("--no-report", action="store_true", help="do not post the results to the platform")
    return parser


def installed_version() -> str:
    """This CLI's release version: stamped into the wheel when a release publishes it, 0.0.0 in a checkout."""
    try:
        return version("mfactory-cli")
    except PackageNotFoundError:
        return "0.0.0"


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
        raise AgentError(f"{', '.join(absent)} is not set. Export it in your shell: the CLI does not read .env")
    return _real_evaluator()


def _evaluate(agent: AgentSpec, evaluator: EvalRunner) -> EvalReport:
    """Run one agent's cases, printing each as it finishes, and the result."""
    print(f"{agent.name}  {agent.model}  {len(agent.cases)} cases", flush=True)
    report: EvalReport = evaluator.evaluate(agent, _show_progress)
    print(report_line(report), flush=True)
    return report


def _eval(
    args: argparse.Namespace,
    agents: AgentSet,
    home: Path,
    env: Mapping[str, str],
    given: EvalRunner | None,
    api: PlatformApi,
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
            reports.append(_evaluate(agent, evaluator))
            if not args.no_report:
                _report(api, reports[-1])
    asked_for_nothing_to_run: bool = bool(args.names) and bool(without)
    broken: bool = not args.names and not args.changed and bool(agents.problems)
    if broken:
        print(
            "\nNot evaluated, because they have problems:", *(f"  {problem}" for problem in agents.problems), sep="\n"
        )
    return 1 if broken or asked_for_nothing_to_run or any(not report.ok for report in reports) else 0


def _report(api: PlatformApi, report: EvalReport) -> None:
    """Post a finished run to the platform. A platform that is not running is a warning, not a failure."""
    try:
        run_id: int = api.post_run(report)
    except PlatformError as e:
        print(f"warning: {report.agent}'s results were not reported: {e}. --no-report skips this.", file=sys.stderr)
    else:
        print(f"reported as eval run {run_id}", flush=True)


def _deploy(
    args: argparse.Namespace,
    agents: AgentSet,
    env: Mapping[str, str],
    given: EvalRunner | None,
    api: PlatformApi,
) -> int:
    agent: AgentSpec = agents.get(args.name)
    if agent.kind == "default":
        raise AgentError(f'"{agent.name}" is a default agent, managed by the app: it is always live')
    known: Deployed | None = api.deployed().get(agent.name)  # asks the platform first: evals cost model calls
    warning: str | None = version_warning(installed_version(), api.version())
    if warning:
        print(f"warning: {warning}", file=sys.stderr)
    if known is not None and known.content_hash == agent.content_hash:
        print(f"{agent.name} is already deployed as v{known.version}: nothing changed")
        return 0
    run_id: int | None = None
    if args.skip_evals:
        print("evals skipped")
    elif not agent.cases:
        print(f"{agent.name}: no eval cases, deploying without evals")
    else:
        report: EvalReport = _evaluate(agent, _evaluator(given, [agent], env))
        if not report.ok:
            print(f"{agent.name} was not deployed: its evals did not pass. --skip-evals deploys anyway.")
            _report(api, report)
            return 1
        run_id = api.post_run(report)
    outcome = api.deploy(agent.name, run_id)
    vouched: str = f", eval run {outcome.eval_run}" if outcome.eval_run is not None else ", no evals"
    print(f"{agent.name} deployed as v{outcome.version}{vouched}")
    return 0


def _list(agents: AgentSet, api: PlatformApi) -> int:
    try:
        deployed: dict[str, Deployed] | None = api.deployed()
    except PlatformError:
        deployed = None  # no platform running: list what the home has, without the deployed columns
    print(agents_list(agents, deployed))
    return 1 if agents.problems else 0


def main(
    argv: Sequence[str] | None = None,
    *,
    env: Mapping[str, str] | None = None,
    cwd: Path | None = None,
    evaluator: EvalRunner | None = None,
    api: PlatformApi | None = None,
) -> int:
    args = _parser().parse_args(argv)
    environment: Mapping[str, str] = os.environ if env is None else env
    try:
        home: Path = find_home(cwd or Path.cwd(), environment)
        agents: AgentSet = AgentLoader().load(home)
        platform: PlatformApi = api or HttpPlatformApi(environment.get(URL_ENV, DEFAULT_URL))
        if args.command == "eval":
            return _eval(args, agents, home, environment, evaluator, platform)
        if args.action == "show":
            print(agent_detail(agents.get(args.name)))
            return 0
        if args.action == "deploy":
            return _deploy(args, agents, environment, evaluator, platform)
        return _list(agents, platform)
    except FactoryError as e:
        print(f"Error: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
