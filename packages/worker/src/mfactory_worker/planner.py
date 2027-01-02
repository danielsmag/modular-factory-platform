"""Answers what people ask the planner, and compares the open jobs when the scheduler asks for it.

``Planner`` takes a message, builds what its author sees and may do, and runs the ``planner`` agent with tools that
read the platform and change jobs as that person (``mfactory_core.planner.tools``). The rights are looked up when the
message is answered, so someone who lost a project a moment ago gets nothing of it. The home's policies are asked about
every call, a change's with the job it is about, so a team's policy holds for that team's jobs.

A scan (``mfactory_core.planner.scans``) has nobody behind it. It sees every job, so its tools change none: they read
jobs and report findings, which people then decide about.

A scheduled question (``mfactory_core.planner.tasks``) is answered as its owner, with the tools that only read: they are
not there to ask for a change or to agree to one.

Each source of messages has a thread and a ``Planner`` of its own, beside the worker's loop and ``Answerer``, so a chat
waits for neither a long build nor a scan.
"""

import logging
import threading
from collections.abc import Callable, Mapping
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Final
from zoneinfo import ZoneInfo

from mfactory_agents import (
    AgentLoader,
    AgentResult,
    AgentRunner,
    AgentSpec,
    RunEvent,
    TokensUsed,
    ToolEnded,
    ToolStarted,
    running_agent,
)
from mfactory_agents.model import AgentError
from mfactory_agents.policies import Decision, PolicySet, RunScope
from mfactory_agents.store import AgentStore
from mfactory_connections import ModelKeys, needs_key
from mfactory_core.budgets import Budgets
from mfactory_core.errors import FactoryError
from mfactory_core.jobs import MAX_TEXT_CHARS, JobActions, JobService, clip
from mfactory_core.planner import (
    AGENT,
    TOOLS,
    Findings,
    Message,
    MessageSource,
    PlannerCall,
    PlannerStore,
    PlannerTools,
    Scans,
    ScanTools,
    Target,
    Tasks,
)
from mfactory_core.pricing import PriceBook
from mfactory_core.reads import FactoryReads
from mfactory_core.redact import Redactor, env_secrets
from mfactory_core.usage import TokenUsage
from mfactory_core.users import Viewer, holder_team
from mfactory_worker.polling import poll

log = logging.getLogger("mfactory.worker")

MAX_MINUTES: Final = 10
"""The longest an answer may take, whatever the agent allows: less than the time after which a message is given up."""
MAX_ARG_CHARS: Final = 200
"""The most of one argument of a tool call that the page is shown."""
MAX_EARLIER_CHARS: Final = 30_000
"""The most of the conversation so far that the planner is given again. The oldest is left out first."""


class Planner:
    """Takes the messages of one ``source``. Like ``Answerer`` it needs a ``runner`` and ``snapshots`` of its own.

    ``viewer_of`` gives what the author of a message sees, by username, and raises a FactoryError for someone who may
    not ask. ``reads`` gives what a viewer reads, and ``actions`` what they may change for the message with that id.
    ``policies`` reads the home's policies; a file that cannot be read fails the message, as it parks a job's step.
    ``scans`` and ``findings`` are what a scan is given, and where it reports. ``tasks`` are the scheduled questions,
    which a person may also make and delete in the chat.
    """

    def __init__(
        self,
        name: str,
        messages: PlannerStore,
        viewer_of: Callable[[str], Viewer],
        reads: Callable[[Viewer], FactoryReads],
        actions: Callable[[Viewer, int], JobActions],
        jobs: JobService,
        deployments: AgentStore,
        loader: AgentLoader,
        runner: AgentRunner,
        env: Mapping[str, str],
        snapshots: Path,
        keys: ModelKeys,
        scans: Scans,
        findings: Findings,
        tasks: Tasks,
        source: MessageSource = "chat",
        prices: PriceBook | None = None,
        policies: Callable[[], PolicySet | None] = lambda: None,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
        poll_seconds: float = 1.0,
        budgets: Budgets | None = None,
    ) -> None:
        self._name: str = name
        self._messages: PlannerStore = messages
        self._viewer_of: Callable[[str], Viewer] = viewer_of
        self._reads: Callable[[Viewer], FactoryReads] = reads
        self._actions: Callable[[Viewer, int], JobActions] = actions
        self._jobs: JobService = jobs
        self._policies: Callable[[], PolicySet | None] = policies
        self._deployments: AgentStore = deployments
        self._loader: AgentLoader = loader
        self._runner: AgentRunner = runner
        self._env: Mapping[str, str] = env
        self._snapshots: Path = snapshots
        self._keys: ModelKeys = keys
        self._scans: Scans = scans
        self._findings: Findings = findings
        self._tasks: Tasks = tasks
        self._source: MessageSource = source
        self._prices: PriceBook = prices or PriceBook()
        self._clock: Callable[[], datetime] = clock
        self._poll_seconds: float = poll_seconds
        self._budgets: Budgets = budgets or Budgets(None)

    def run_forever(self, stop: threading.Event) -> None:
        poll(self.answer_one, stop, self._poll_seconds, "planner message")

    def answer_one(self) -> bool:
        """Take one message and answer it. False when none was waiting."""
        message: Message | None = self._messages.claim(self._name, self._source)
        if message is None:
            return False
        secrets: list[str] = env_secrets(self._env)
        used = TokenUsage()
        calls: dict[str, PlannerCall] = {}
        model, answer, error = "", "", ""

        def listener(event: RunEvent) -> None:
            nonlocal used
            if isinstance(event, TokensUsed):  # a run that fails half way has cost something too
                used = event.usage
            elif isinstance(event, ToolStarted):
                calls[event.call_id] = PlannerCall(
                    event.name, _shown(event.args, Redactor(secrets)), change=TOOLS.get(event.name, False)
                )
                self._messages.progress(message.id, self._name, list(calls.values()))
            elif isinstance(event, ToolEnded) and event.call_id in calls:
                failed: bool = event.error or event.output.startswith("Error: ")
                calls[event.call_id] = replace(calls[event.call_id], status="error" if failed else "ok")
                self._messages.progress(message.id, self._name, list(calls.values()))

        try:
            if spent := self._budgets.problem():
                raise AgentError(spent)
            scan: bool = message.source == "scan"
            # A scan has no author. Only the message's source says so: a chat with no author may not see everything.
            viewer: Viewer = Viewer() if scan else self._viewer_of(message.username)
            agent: AgentSpec = self._agent(secrets)
            model = agent.model
            result: AgentResult = self._runner.run(
                agent,
                self._scans.text(self._findings) if scan else self._text(message, viewer),
                tools=self._tools(message, viewer, Redactor(secrets)),
                listener=listener,
            )
            used = result.usage if result.usage.total else used
            answer = result.text.strip()
            error = "" if answer or scan else "the planner gave no answer"
        except Exception as e:  # a model or the network can raise anything: this message failed, not the worker
            error = str(e) if isinstance(e, FactoryError) else f"{type(e).__name__}: {e}"
        redact = Redactor(secrets)
        kept: bool = self._messages.finish(
            message.id,
            self._name,
            answer=clip(redact(answer), MAX_TEXT_CHARS),
            error=redact(error),
            model=model,
            usage=used if used.total else None,
            cost=self._prices.cost(model, used) if used.total else None,
        )
        if not kept:
            log.warning("planner message %s: it was given up meanwhile, so the answer is dropped", message.id)
        elif error:
            log.warning("planner message %s: %s", message.id, redact(error))
        else:
            log.info("planner message %s: answered with %s, %d tokens", message.id, model, used.total)
        return True

    def _tools(self, message: Message, viewer: Viewer, redact: Redactor) -> list[Callable[..., str]]:
        policies: PolicySet | None = self._policies()

        def check(tool: str, change: bool, target: Target) -> str:
            if policies is None:
                return ""
            teams = frozenset(t for t in (holder_team(target.assignee), viewer.team_of(target.project)) if t)
            scope = RunScope(AGENT, target.project, target.pipe, teams)
            decision: Decision = policies.decide(scope, tool, writing=change)
            if decision.message:
                log.info("planner message %s: %s %s", message.id, tool, decision.message)
            return "" if decision.allowed else decision.message

        if message.source == "scan":
            return ScanTools(self._reads(viewer), self._findings, check, redact).all()
        tools = PlannerTools(
            self._reads(viewer),
            self._actions(viewer, message.id),
            self._jobs,
            self._tasks,
            message.username,
            message.tz,
            check,
            lambda project, usd: self._budgets.set_cap(viewer, project, usd, "planner"),
        )
        # Only what a person sends in the chat may change anything, so a new source starts with reading.
        return tools.all() if message.source == "chat" else tools.reading()

    def _agent(self, secrets: list[str]) -> AgentSpec:
        """The planner as deployed, else the default. The key it uses is added to ``secrets``.

        Its own tools and connections are left out: they would not know who asks, so they could show someone what
        they may not see.
        """
        agent: AgentSpec | None = running_agent(AGENT, self._deployments, self._loader, self._snapshots)
        if agent is None:
            raise AgentError(f'there is no agent "{AGENT}"')
        if agent.a2a is not None:
            raise AgentError("the planner cannot run elsewhere: give it a model, and no a2a connection")
        agent = replace(
            agent,
            tools=(),
            connections={},
            workspace="none",
            outcomes=(),
            timeout_minutes=min(agent.timeout_minutes or MAX_MINUTES, MAX_MINUTES),
        )
        found = self._keys.find(agent.provider, agent.key)
        if found is not None:
            secrets.append(found.api_key)
        elif needs_key(agent.provider):
            raise AgentError(f"the planner needs a key for {agent.provider}: {self._keys.advice(agent.provider)}")
        return agent

    def _text(self, message: Message, viewer: Viewer) -> str:
        now: str = f"{self._clock():%A %Y-%m-%d %H:%M} UTC"
        if viewer.access is None:
            who: str = "You are talking to someone who is not signed in: this platform has no sign-in."
        else:
            user = viewer.access.user
            teams: str = ", ".join(sorted(viewer.access.teams)) or "none"
            who = f"You are talking to {user.name} (username {user.username}, teams: {teams})."
        if message.tz:
            now += f", {self._clock().astimezone(ZoneInfo(message.tz)):%A %H:%M} for them ({message.tz})"
        parts: list[str] = [f"{who} It is {now}."]
        if message.source == "task":
            parts.append(
                "They are not there now. This is a question of theirs that is asked on a schedule "
                f"({message.context}), and they read the answer later on their home page. You can only read, so do not "
                "ask anything back, and propose a change in words."
            )
        elif message.source == "mcp":
            parts.append(
                "They ask through a coding tool, where you can only read. When they want a change to a job or a "
                "scheduled question, say what they can write to you in the Planner chat on the platform's page."
            )
        elif message.context:
            parts.append(f"The page they have open: {message.context}")
        parts += self._warnings(viewer)
        earlier: str = self._earlier(message)
        if earlier:
            parts += ["# What was said before", earlier]
        return "\n\n".join([*parts, "# The message", message.question])

    def _warnings(self, viewer: Viewer) -> list[str]:
        """What to tell an admin about the budgets, whatever they ask."""
        lines: list[str] = []
        for budget in self._budgets.warnings(viewer):
            whose: str = budget.project or "the organization"
            sums: str = f"${budget.spent.usd:,.2f} of ${budget.cap.monthly_usd:,.2f} spent"
            out: datetime | None = budget.runs_out_at
            lines.append(f"- {whose}: {'reached' if out is None else f'expected to run out on {out:%d %B}'}, {sums}")
        return ["\n".join(["Budgets to warn them about:", *lines])] if lines else []

    def _earlier(self, message: Message) -> str:
        """The turns before ``message`` that have an answer, oldest first, as many of the last as there is room for."""
        kept: list[str] = []
        room: int = MAX_EARLIER_CHARS
        for turn in reversed(self._messages.conversation(message.conversation)):
            if turn.id >= message.id or not turn.answer:
                continue
            text: str = f"They asked: {turn.question}\n\nYou answered: {turn.answer}"
            if len(text) > room:
                break
            kept.append(text)
            room -= len(text)
        return "\n\n".join(reversed(kept))


def _shown(args: Mapping[str, Any], redact: Redactor) -> dict[str, Any]:
    """A call's arguments for the page: short, and with no secret."""
    return {name: clip(redact(str(value)), MAX_ARG_CHARS) for name, value in args.items() if value is not None}
