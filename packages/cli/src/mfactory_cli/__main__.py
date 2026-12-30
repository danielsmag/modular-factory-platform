"""``mfactory-cli``: the command line for agents.

    mfactory-cli agents list
    mfactory-cli agents show reviewer
    mfactory-cli eval reviewer          run one agent's eval cases
    mfactory-cli eval --changed         only agents with uncommitted changes in their folder
    mfactory-cli eval                   every agent that has cases
    mfactory-cli agents deploy reviewer run its evals, then deploy it if they pass
    mfactory-cli skills install         teach your coding tool to use the platform
    mfactory-cli skills update          after upgrading this CLI

``eval`` and ``agents deploy`` exit 1 when an agent is under its ``pass_rate``, so both work as a CI step.
``eval`` posts each report to the running platform when it answers, and ``deploy`` asks the platform to
store the draft as the agent's next version. The command line is a Typer app. ``main`` is the composition
root: it builds the app around the environment, the runner and the platform client it was given, and each
command, when it runs, finds the home, loads the agents and, for evals, builds the runner and scorers. A
test passes an ``EvalRunner`` built from fakes and a fake platform.
"""

import os
import sys
from collections.abc import Mapping, Sequence
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from typing import Annotated

import typer

from mfactory.sdk import Connection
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
from mfactory_cli import skills
from mfactory_cli.changed import changed_agent_names
from mfactory_cli.platform import (
    DEFAULT_URL,
    PASSWORD_ENV,
    URL_ENV,
    USERNAME_ENV,
    Deployed,
    HttpPlatformApi,
    PlatformApi,
    PlatformError,
    version_warning,
)
from mfactory_cli.render import agent_detail, agents_list, case_lines, report_line
from mfactory_core.errors import FactoryError
from mfactory_core.home import find_home
from mfactory_core.skill_kit import SkillKit, shipped_skills

PROG = "mfactory-cli"
UserOption = Annotated[
    bool | None, typer.Option("--user/--home", help="your own folder, for every repository; or the home repository")
]
ToolOption = Annotated[
    list[skills.Tool] | None, typer.Option("--tool", help="your coding tool. Give it again for another one")
]
ForceOption = Annotated[bool, typer.Option("--force", help="also replace files that you changed")]


def installed_version() -> str:
    """This CLI's release version: stamped into the wheel when a release publishes it, 0.0.0 in a checkout."""
    try:
        return version("mfactory-cli")
    except PackageNotFoundError:
        return "0.0.0"


def _real_evaluator() -> EvalRunner:
    """The runner and scorers that call a model. Imported here: LangGraph is slow to import, and ``list`` needs none."""
    from mfactory_agents.langgraph_runner import LangGraphRunner
    from mfactory_agents.mcp_tools import connection_tools, resolve, servers_from
    from mfactory_agents.scorers import AgentEvalsTrajectory, OpenEvalsJudge

    return EvalRunner(
        LangGraphRunner(),
        OpenEvalsJudge(),
        AgentEvalsTrajectory(),
        lambda agent: connection_tools(resolve(agent.connections, servers_from(Connection.get))),
    )


def _show_progress(result: CaseResult) -> None:
    print("\n".join(case_lines(result)), flush=True)


def _selected(names: Sequence[str], changed: bool, agents: AgentSet, home: Path) -> list[str]:
    """The agents to evaluate: those named, those changed, or every agent."""
    if names:
        return list(dict.fromkeys(names))
    if changed:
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
    asked: Sequence[str],
    changed: bool,
    no_report: bool,
    agents: AgentSet,
    home: Path,
    env: Mapping[str, str],
    given: EvalRunner | None,
    api: PlatformApi,
) -> int:
    names: list[str] = _selected(asked, changed, agents, home)
    if not names:
        print("No agent has changed." if changed else "No agents.")
        return 0
    chosen: list[AgentSpec] = [agents.get(name) for name in names]
    without: list[AgentSpec] = [agent for agent in chosen if not agent.cases]
    for agent in without:
        print(f"{agent.name}: no eval cases{'' if asked else ', skipped'}")
    reports: list[EvalReport] = []
    runnable: list[AgentSpec] = [agent for agent in chosen if agent.cases]
    if runnable:
        evaluator: EvalRunner = _evaluator(given, runnable, env)
        for agent in runnable:
            reports.append(_evaluate(agent, evaluator))
            if not no_report:
                _report(api, reports[-1])
    asked_for_nothing_to_run: bool = bool(asked) and bool(without)
    broken: bool = not asked and not changed and bool(agents.problems)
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
    name: str,
    skip_evals: bool,
    agents: AgentSet,
    env: Mapping[str, str],
    given: EvalRunner | None,
    api: PlatformApi,
) -> int:
    agent: AgentSpec = agents.get(name)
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
    if skip_evals:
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


def _app(
    env: Mapping[str, str], cwd: Path | None, evaluator: EvalRunner | None, api: PlatformApi | None
) -> typer.Typer:
    """The command line, with its commands closed over what ``main`` was given.

    A command finds the home and loads the agents when it runs, not here, so ``--help`` works outside a home.
    Each command ends with ``typer.Exit(code)``, which is the process's exit code.
    """
    app = typer.Typer(
        name=PROG,
        help="List agents, run their evals, and install the skills for your coding tool.",
        no_args_is_help=True,
        add_completion=False,
        pretty_exceptions_enable=False,  # a FactoryError is reported by `main`; a bug gets Python's plain traceback
    )
    agents_app = typer.Typer(no_args_is_help=True)
    app.add_typer(agents_app, name="agents", help="list, show or deploy agents")

    def load() -> tuple[Path, AgentSet, PlatformApi]:
        home: Path = find_home(cwd or Path.cwd(), env)
        platform: PlatformApi = api or HttpPlatformApi(
            env.get(URL_ENV, DEFAULT_URL), env.get(USERNAME_ENV, ""), env.get(PASSWORD_ENV, "")
        )
        return home, AgentLoader().load(home), platform

    skills_app = typer.Typer(no_args_is_help=True)
    app.add_typer(skills_app, name="skills", help="install or update the skills that teach a coding tool the platform")

    def kit() -> SkillKit:
        return SkillKit(installed_version(), shipped_skills())

    @skills_app.command("install", help="write the skills where your coding tool looks. Asks what no option says")
    def install_skills(user: UserOption = None, tool: ToolOption = None, force: ForceOption = False) -> None:
        tools: list[skills.Tool] = tool or skills.ask_tools()
        own: bool = skills.ask_user_level() if user is None else user
        [root] = skills.roots(own, cwd or Path.cwd(), env)
        raise typer.Exit(skills.install(kit(), root, tools, force, env))

    @skills_app.command("update", help="bring every installed copy to this release. Exits 1 if it kept your changes")
    def update_skills(user: UserOption = None, tool: ToolOption = None, force: ForceOption = False) -> None:
        places: list[Path] = skills.roots(user, cwd or Path.cwd(), env)
        raise typer.Exit(skills.update(kit(), places, tool or list(skills.Tool), force))

    @agents_app.command("list", help="the default agents and the home's, with any problems")
    def list_agents() -> None:
        home, agents, platform = load()
        code: int = _list(agents, platform)
        warning: str | None = skills.old_kit_warning(kit(), [Path.home(), home], installed_version())
        if warning:
            print(f"warning: {warning}", file=sys.stderr)
        raise typer.Exit(code)

    @agents_app.command("show", help="one agent after `extends` is merged: its settings and full prompt")
    def show_agent(name: str) -> None:
        _, agents, _ = load()
        print(agent_detail(agents.get(name)))

    @agents_app.command("deploy", help="run an agent's evals, then deploy it to the platform if they pass")
    def deploy_agent(
        name: str,
        skip_evals: Annotated[bool, typer.Option("--skip-evals", help="deploy without running the evals")] = False,
    ) -> None:
        _, agents, platform = load()
        raise typer.Exit(_deploy(name, skip_evals, agents, env, evaluator, platform))

    @app.command("eval", help="run eval cases; exits 1 when an agent is under its pass_rate")
    def eval_agents(
        names: Annotated[
            list[str] | None,
            typer.Argument(metavar="NAME", help="the agents to run. Without any: every agent"),
        ] = None,
        changed: Annotated[
            bool, typer.Option("--changed", help="only agents with uncommitted changes in agents/")
        ] = False,
        no_report: Annotated[bool, typer.Option("--no-report", help="do not post the results to the platform")] = False,
    ) -> None:
        home, agents, platform = load()
        raise typer.Exit(_eval(names or [], changed, no_report, agents, home, env, evaluator, platform))

    return app


def main(
    argv: Sequence[str] | None = None,
    *,
    env: Mapping[str, str] | None = None,
    cwd: Path | None = None,
    evaluator: EvalRunner | None = None,
    api: PlatformApi | None = None,
) -> int:
    """Run the command line and return its exit code: 0, 1 for a failure, 2 for a command line that is wrong."""
    app: typer.Typer = _app(os.environ if env is None else env, cwd, evaluator, api)
    try:
        app(args=None if argv is None else list(argv), prog_name=PROG)
    except SystemExit as e:  # Typer ends every run it handles with sys.exit: a command, --help or a usage error
        return e.code if isinstance(e.code, int) else 0
    except FactoryError as e:
        print(f"Error: {e}", file=sys.stderr)
        return 1
    return 0  # not reached: Typer always exits


if __name__ == "__main__":
    raise SystemExit(main())
