"""Runs an agent with LangGraph: a tool-calling loop around one chat model.

The only module that imports LangGraph or LangChain, so replacing them touches this file and nothing
else. It is the ``run`` extra's: importing it needs ``mfactory-agents[run]``.
"""

from typing import Any

from langchain.agents import create_agent
from langchain.chat_models import init_chat_model
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage
from langgraph.errors import GraphRecursionError

from mfactory_agents.loader import TOOLS_FILE
from mfactory_agents.model import AgentError, AgentSpec
from mfactory_agents.runner import AgentResult, ToolCall, parse_outcome, system_prompt
from mfactory_agents.tools import load_tool_functions


class LangGraphRunner:
    """Adapter: ``AgentRunner`` over ``langchain.agents.create_agent``, which builds the LangGraph graph.

    The model comes from ``agent.model`` (``provider:model``) and its key from the environment. A graph is
    built once per agent content, so an eval of many cases imports ``tools.py`` once.
    """

    def __init__(self) -> None:
        self._graphs: dict[tuple[str, str], Any] = {}

    def run(self, agent: AgentSpec, text: str) -> AgentResult:
        try:
            state: dict[str, Any] = self._graph(agent).invoke(
                {"messages": [HumanMessage(text)]}, config={"recursion_limit": agent.max_steps}
            )
        except GraphRecursionError:
            raise AgentError(f"{agent.name}: no final answer within max_steps = {agent.max_steps}") from None
        messages: list[BaseMessage] = state["messages"]
        answers: list[AIMessage] = [message for message in messages if isinstance(message, AIMessage)]
        answer: str = answers[-1].text if answers else ""
        calls: tuple[ToolCall, ...] = tuple(
            ToolCall(call["name"], dict(call["args"])) for message in answers for call in message.tool_calls
        )
        return AgentResult(answer, parse_outcome(answer, agent.outcomes), calls)

    def _graph(self, agent: AgentSpec) -> Any:
        key: tuple[str, str] = (agent.name, agent.content_hash)
        if key not in self._graphs:
            self._graphs[key] = create_agent(
                init_chat_model(agent.model), tools=self._tools(agent), system_prompt=system_prompt(agent)
            )
        return self._graphs[key]

    @staticmethod
    def _tools(agent: AgentSpec) -> list[Any]:
        if not agent.tools:
            return []
        if agent.folder is None:
            raise AgentError(f"{agent.name}: a default agent has no tools.py to load its tools from")
        return list(load_tool_functions(agent.folder / TOOLS_FILE, agent.tools))
