"""Runs an agent with LangGraph: a tool-calling loop around one chat model.

The only module that imports LangGraph or LangChain, so replacing them touches this file and nothing
else. It is the ``run`` extra's: importing it needs ``mfactory-agents[run]``.
"""

import logging
import os
import time
from collections.abc import Callable, Mapping, Sequence
from typing import Any, Final

from langchain.agents import create_agent
from langchain.agents.middleware import wrap_tool_call
from langchain.chat_models import init_chat_model
from langchain_core.messages import AIMessage, AIMessageChunk, BaseMessage, HumanMessage, ToolMessage
from langchain_core.tools import StructuredTool
from langgraph.errors import GraphRecursionError

from mfactory_agents.loader import TOOLS_FILE
from mfactory_agents.model import AgentError, AgentSpec
from mfactory_agents.policies import Decision, ToolGuard
from mfactory_agents.runner import (
    AgentResult,
    AgentTool,
    ModelCredentials,
    ModelKeys,
    Noted,
    RunEvent,
    RunListener,
    SchemaTool,
    TextDelta,
    TextDone,
    TokensUsed,
    ToolCall,
    ToolEnded,
    ToolStarted,
    parse_outcome,
    system_prompt,
)
from mfactory_agents.tools import load_tool_functions
from mfactory_agents.workspace_tools import READ_ONLY_TOOLS
from mfactory_core.usage import TokenUsage

log = logging.getLogger("mfactory.agents")


class _Narrator:
    """Turns what LangGraph streams into the run events a ``RunListener`` takes.

    The ``messages`` stream gives the model's text a piece at a time; the ``values`` stream gives the whole state after
    each step, which is where a model turn ends, where its tool calls are known, and where their answers arrive. A model
    that does not stream gives its whole text at the end of its turn, and is told as one piece.
    """

    def __init__(self, listener: RunListener) -> None:
        self._listener = listener
        self._seen = 0  # how many messages of the state have been told
        self._turn = 0
        self._streamed: set[int] = set()
        self._usage = TokenUsage()

    def _tell(self, event: RunEvent) -> None:
        try:
            self._listener(event)
        except Exception:  # a page that cannot be told must not stop the agent
            log.exception("a run listener failed")

    def note(self, text: str) -> None:
        self._tell(Noted(text))

    def chunk(self, message: object) -> None:
        if isinstance(message, AIMessageChunk) and message.text:
            self._streamed.add(self._turn)
            self._tell(TextDelta(self._turn, message.text))

    def state(self, messages: Sequence[BaseMessage]) -> None:
        for message in messages[self._seen :]:
            if isinstance(message, AIMessage):
                text: str = message.text
                if text and self._turn not in self._streamed:
                    self._tell(TextDelta(self._turn, text))
                if text:
                    self._tell(TextDone(self._turn))
                self._turn += 1
                for call in message.tool_calls:
                    self._tell(ToolStarted(call["id"] or "", call["name"], dict(call["args"])))
            elif isinstance(message, ToolMessage):
                self._tell(ToolEnded(message.tool_call_id, message.text, message.status == "error"))
        self._seen = len(messages)
        used: TokenUsage = usage_of(messages)
        if used != self._usage:
            self._usage = used
            self._tell(TokensUsed(used))


LANGSMITH_SWITCHES: Final[tuple[str, ...]] = ("LANGSMITH_TRACING", "LANGCHAIN_TRACING_V2")
"""The variables that make LangChain send every prompt, tool call and file to LangSmith's cloud."""


def keep_langsmith_off() -> None:
    """Turn LangSmith's export off, as the runs' trace is kept in the platform's own database.

    LangChain reads these variables when it first runs, so a runner does this before it can run anything.
    """
    for name in LANGSMITH_SWITCHES:
        if os.environ.get(name, "").strip().lower() in {"1", "true", "yes", "on"}:
            log.warning("%s was set: LangSmith export is turned off, a trace stays in the platform's database", name)
        os.environ[name] = "false"


TAKE_EFFORT: Final[tuple[str, ...]] = (
    "anthropic:claude-opus-5-6",
    "anthropic:claude-sonnet-5-6",
    "anthropic:claude-haiku-5-5",
)
"""Models that take ``low``, ``medium`` and ``high`` by Anthropic's documentation, and whose LangChain profile does not
say so. A model with neither is not sent an effort: one that takes none refuses the whole call."""


class LangGraphRunner:
    """Adapter: ``AgentRunner`` over ``langchain.agents.create_agent``, which builds the LangGraph graph.

    The model comes from ``agent.model`` (``provider:model``). Its key comes from ``keys`` when that finds one, asked
    at every run so a connection changed in the web applies at once; else the provider's own environment variable.
    A graph is built once per agent content and effort, so an eval of many cases imports ``tools.py`` once; a run that
    is given tools of its own, or a guard, builds its graph for that run.
    """

    def __init__(self, keys: ModelKeys | None = None, clock: Callable[[], float] = time.monotonic) -> None:
        keep_langsmith_off()
        self._keys = keys
        self._clock = clock
        self._graphs: dict[tuple[str, str, str, str, str], tuple[Any, str]] = {}

    def run(
        self,
        agent: AgentSpec,
        text: str,
        tools: Sequence[AgentTool] = (),
        listener: RunListener | None = None,
        guard: ToolGuard | None = None,
    ) -> AgentResult:
        started: float = self._clock()
        state: dict[str, Any] | None = None
        narrator: _Narrator | None = _Narrator(listener) if listener else None
        try:
            graph, note = self._graph(agent, tools, guard)
            if narrator and note:
                narrator.note(note)
            stream = graph.stream(
                {"messages": [HumanMessage(text)]},
                config={"recursion_limit": agent.max_steps},
                # `values` is the state after each step, so a cap is checked between steps; `messages` is the model's
                # text as it is written, only asked for when someone listens.
                stream_mode=["messages", "values"] if narrator else ["values"],
            )
            for mode, payload in stream:
                if mode == "messages":
                    assert narrator is not None
                    narrator.chunk(payload[0])
                    continue
                state = payload
                if narrator:
                    narrator.state(payload["messages"])
                self._check_caps(agent, usage_of(payload["messages"]), self._clock() - started)
        except GraphRecursionError:
            raise AgentError(f"{agent.name}: no final answer within max_steps = {agent.max_steps}") from None
        messages: list[BaseMessage] = state["messages"] if state else []
        answers: list[AIMessage] = [message for message in messages if isinstance(message, AIMessage)]
        answer: str = answers[-1].text if answers else ""
        calls: tuple[ToolCall, ...] = tuple(
            ToolCall(call["name"], dict(call["args"])) for message in answers for call in message.tool_calls
        )
        return AgentResult(answer, parse_outcome(answer, agent.outcomes), calls, usage_of(messages))

    @staticmethod
    def _check_caps(agent: AgentSpec, used: TokenUsage, seconds: float) -> None:
        """Stop the run when it has passed a cap of the agent. A model call in flight is not cut short."""
        if agent.max_tokens_total is not None and used.total > agent.max_tokens_total:
            raise AgentError(
                f"{agent.name}: used {used.total} tokens, over its max_tokens_total of {agent.max_tokens_total}"
            )
        if agent.timeout_minutes is not None and seconds > agent.timeout_minutes * 60:
            raise AgentError(
                f"{agent.name}: ran for {seconds / 60:.0f} minutes, over its timeout_minutes of {agent.timeout_minutes}"
            )

    def _graph(self, agent: AgentSpec, tools: Sequence[AgentTool], guard: ToolGuard | None) -> tuple[Any, str]:
        """The agent's graph, and what to say in the trace about its effort."""
        credentials: ModelCredentials | None = self._keys(agent) if self._keys else None
        key: tuple[str, str, str, str, str] = (
            agent.name,
            agent.content_hash,
            agent.effort or "",
            credentials.api_key if credentials else "",
            credentials.base_url if credentials else "",
        )
        own: bool = bool(tools) or guard is not None
        if own or key not in self._graphs:
            functions: list[Any] = self._tools(agent)
            model, note = _model(agent, credentials)
            graph: Any = create_agent(
                model,
                tools=[*functions, *map(_as_langchain, tools)],
                system_prompt=system_prompt(agent),
                middleware=[] if guard is None else [_guarding(guard, _writing(functions, tools))],
            )
            if own:
                return graph, note
            self._graphs[key] = (graph, note)
        return self._graphs[key]

    @staticmethod
    def _tools(agent: AgentSpec) -> list[Any]:
        if not agent.tools:
            return []
        if agent.folder is None:
            raise AgentError(f"{agent.name}: a default agent has no tools.py to load its tools from")
        return list(load_tool_functions(agent.folder / TOOLS_FILE, agent.tools))


def _name(tool: Any) -> str:
    return getattr(tool, "name", None) or tool.__name__


def _writing(own: Sequence[Any], tools: Sequence[AgentTool]) -> dict[str, bool]:
    """Which tools of a run can change something. What the platform cannot tell of, as an agent's own function,
    can."""
    found: dict[str, bool] = {_name(tool): True for tool in own}
    for tool in tools:
        read_only: bool = tool.read_only if isinstance(tool, SchemaTool) else _name(tool) in READ_ONLY_TOOLS
        found[_name(tool)] = not read_only
    return found


def _guarding(guard: ToolGuard, writing: Mapping[str, bool]) -> Any:
    """The middleware that asks ``guard`` before each tool call. A refused one is not made: its answer is an error."""

    @wrap_tool_call
    def policies(request: Any, handler: Callable[[Any], Any]) -> Any:
        call = request.tool_call
        decision: Decision = guard(call["name"], writing.get(call["name"], True))
        if decision.allowed:
            return handler(request)
        return ToolMessage(decision.message, tool_call_id=call["id"], name=call["name"], status="error")

    return policies


def _as_langchain(tool: AgentTool) -> Any:
    if not isinstance(tool, SchemaTool):
        return tool  # LangChain reads a function's signature and docstring itself
    return StructuredTool.from_function(
        lambda **args: tool.call(args),
        name=tool.name,
        description=tool.description,
        args_schema=dict(tool.schema),
        infer_schema=False,
    )


def _model(agent: AgentSpec, credentials: ModelCredentials | None) -> tuple[Any, str]:
    """The chat model, with the agent's effort when it takes that one, and what to say in the trace about it."""
    options: dict[str, Any] = _client_options(agent, credentials)
    model: Any = init_chat_model(agent.model, **options)
    if agent.effort is None:
        return model, ""
    levels: Sequence[str] = (getattr(model, "profile", None) or {}).get("reasoning_effort_levels") or ()
    if agent.effort not in levels and agent.model not in TAKE_EFFORT:
        return model, f"Effort {agent.effort} was not used: {agent.model} is not known to take it."
    return init_chat_model(agent.model, **options, reasoning_effort=agent.effort), f"Effort: {agent.effort}"


def _client_options(agent: AgentSpec, credentials: ModelCredentials | None) -> dict[str, Any]:
    """The key and the address as the chat model's constructor takes them (both providers use these names)."""
    if credentials is None:
        return {}
    options: dict[str, Any] = {"api_key": credentials.api_key}
    if credentials.base_url:
        options["base_url"] = credentials.base_url
        if agent.provider == "openai":
            # LangChain asks only OpenAI's own server for the tokens of a streamed answer. Without them a run has no
            # cost, and neither its max_tokens_total nor a budget can stop anything.
            options["stream_usage"] = True
    return options


def usage_of(messages: Sequence[BaseMessage]) -> TokenUsage:
    """The tokens the model reported for its calls in ``messages``."""
    read: int = 0
    written: int = 0
    cached: int = 0
    stored: int = 0
    for message in messages:
        if isinstance(message, AIMessage) and message.usage_metadata:
            read += message.usage_metadata.get("input_tokens", 0)  # already counts the cache tokens
            written += message.usage_metadata.get("output_tokens", 0)
            details = message.usage_metadata.get("input_token_details") or {}
            cached += details.get("cache_read") or 0
            stored += details.get("cache_creation") or 0
    return TokenUsage(read, written, cached, stored)
