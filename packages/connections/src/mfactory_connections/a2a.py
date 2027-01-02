"""Calling an agent the platform does not run, over A2A (Agent2Agent) 1.0, or 0.3 for an older one.

``A2AClient`` is the four calls the platform makes, and ``SdkA2AClient`` the one implementation, on ``a2a-sdk``: only
this module knows the SDK. A call opens its own connection, so nothing is kept between them.

The credentials go with every call, so they go only where the connection says: a card whose interface is at another
origin is refused, or its address is not used at all (``RemoteAddress.fixed``), and no redirect is followed.
"""

import asyncio
import uuid
from collections.abc import Awaitable, Callable, Iterable, Mapping
from dataclasses import dataclass, field, replace
from typing import Final, Literal, Protocol
from urllib.parse import urlsplit

import httpx
from a2a.client import A2ACardResolver, Client, ClientConfig, ClientFactory
from a2a.types.a2a_pb2 import (
    AgentCard,
    AgentInterface,
    CancelTaskRequest,
    GetTaskRequest,
    Message,
    Part,
    Role,
    SendMessageRequest,
    Task,
    TaskState,
)
from a2a.utils.errors import A2AError, TaskNotFoundError
from google.protobuf.json_format import Error as MalformedError

from mfactory_core.errors import FactoryError

type Binding = Literal["JSONRPC", "HTTP+JSON"]
type RemoteState = Literal["working", "completed", "failed", "stopped"]
"""``failed``: it failed, was rejected or was cancelled. ``stopped``: it waits for an answer or a sign-in."""

BINDINGS: Final[tuple[Binding, ...]] = ("JSONRPC", "HTTP+JSON")
TIMEOUT_SECONDS: Final = 60.0
"""For one call. Long, because an agent may do its work before it answers, though it is asked not to."""
CARD_TIMEOUT_SECONDS: Final = 10.0

_STATES: Final[Mapping[int, RemoteState]] = {
    TaskState.TASK_STATE_COMPLETED: "completed",
    TaskState.TASK_STATE_FAILED: "failed",
    TaskState.TASK_STATE_REJECTED: "failed",
    TaskState.TASK_STATE_CANCELED: "failed",
    TaskState.TASK_STATE_INPUT_REQUIRED: "stopped",
    TaskState.TASK_STATE_AUTH_REQUIRED: "stopped",
}
"""Every other state is ``working``."""


class RemoteAgentError(FactoryError):
    """The agent cannot be reached, or does not answer as A2A says."""


@dataclass(frozen=True, slots=True)
class RemoteAddress:
    """Where a connection says the agent is, and how to sign in to it (``remote_address.py``)."""

    url: str
    headers: Mapping[str, str] = field(default_factory=dict, repr=False)  # never in a log
    secrets: tuple[str, ...] = field(default=(), repr=False)
    """Every value a trace must not keep."""
    auth: httpx.Auth | None = field(default=None, repr=False)
    params: Mapping[str, str] = field(default_factory=dict)
    """The query of every call."""
    session_header: str = ""
    """What names the session of a call, where the agent's host keeps a machine for each. "": there are none."""
    fixed: bool = False
    """Calls go to ``url`` whatever address the card gives."""

    def in_session(self, session: str) -> RemoteAddress:
        """The same address, its calls in ``session`` when the host has sessions."""
        if not self.session_header:
            return self
        return replace(self, headers={**self.headers, self.session_header: session})


@dataclass(frozen=True, slots=True)
class RemoteAgent:
    """Where a remote agent is and what it calls itself, read from its card."""

    name: str
    version: str
    url: str
    """The interface the calls go to: at the connection's own origin."""
    binding: Binding
    protocol: str
    """The version of A2A the interface speaks."""
    skills: tuple[str, ...] = ()
    tenant: str = ""
    """What the interface asks every call to name, for a server that hosts several agents."""
    address: RemoteAddress = field(default_factory=lambda: RemoteAddress(""))
    """The connection's, which every call signs in with."""

    def in_session(self, session: str) -> RemoteAgent:
        return replace(self, address=self.address.in_session(session))

    @property
    def label(self) -> str:
        """``Security Reviewer 2.1``."""
        return f"{self.name} {self.version}".strip()


@dataclass(frozen=True, slots=True)
class RemoteTask:
    id: str
    """"" when the agent answered with a message and made no task."""
    state: RemoteState
    text: str
    """The answer when completed, else what the agent said about its state."""
    word: str = ""
    """The agent's own word for the state, such as ``input required``."""
    left_out: tuple[str, ...] = ()
    """The parts of the answer that are not text, by file name or type."""


class A2AClient(Protocol):
    """The four calls the platform makes. Each raises RemoteAgentError."""

    def card(self, address: RemoteAddress) -> RemoteAgent: ...

    def send(self, agent: RemoteAgent, text: str) -> RemoteTask:
        """Give the agent new work, without waiting for its end."""
        ...

    def get(self, agent: RemoteAgent, task_id: str) -> RemoteTask: ...

    def cancel(self, agent: RemoteAgent, task_id: str) -> None: ...


class SdkA2AClient:
    """``A2AClient`` on ``a2a-sdk``. ``transport`` is for a test: what answers in place of the network."""

    def __init__(self, transport: httpx.AsyncBaseTransport | None = None) -> None:
        self._transport = transport

    def card(self, address: RemoteAddress) -> RemoteAgent:
        async def read() -> AgentCard:
            async with self._http(address, CARD_TIMEOUT_SECONDS) as http:
                return await A2ACardResolver(http, address.url).get_agent_card()

        card: AgentCard = _run(read, f"cannot read the agent's card at {address.url}")
        interface: AgentInterface = _interface(card, address)
        return RemoteAgent(
            name=" ".join(card.name.split()),
            version=" ".join(card.version.split()),
            url=address.url if address.fixed else interface.url,
            binding="JSONRPC" if interface.protocol_binding == "JSONRPC" else "HTTP+JSON",
            protocol=interface.protocol_version,
            skills=tuple(skill.name for skill in card.skills),
            tenant=interface.tenant,
            address=address,
        )

    def send(self, agent: RemoteAgent, text: str) -> RemoteTask:
        message = Message(message_id=str(uuid.uuid4()), role=Role.ROLE_USER, parts=[Part(text=text)])

        async def send(client: Client) -> RemoteTask:
            async for answer in client.send_message(SendMessageRequest(message=message)):
                if answer.HasField("task"):
                    return _task(answer.task)
                if answer.HasField("message"):
                    said, left_out = _read(answer.message.parts)
                    return RemoteTask("", "completed", said, left_out=left_out)
            raise RemoteAgentError(f"{agent.label} answered with no task and no message")

        return self._call(agent, send)

    def get(self, agent: RemoteAgent, task_id: str) -> RemoteTask:
        async def get(client: Client) -> RemoteTask:
            try:
                return _task(await client.get_task(GetTaskRequest(id=task_id)))
            except TaskNotFoundError:  # an answer, and the end of the task: asking again cannot help
                return RemoteTask(task_id, "failed", "the agent no longer knows the task", "lost")

        return self._call(agent, get)

    def cancel(self, agent: RemoteAgent, task_id: str) -> None:
        async def cancel(client: Client) -> None:
            await client.cancel_task(CancelTaskRequest(id=task_id))

        self._call(agent, cancel)

    def _http(self, address: RemoteAddress, timeout: float) -> httpx.AsyncClient:
        return httpx.AsyncClient(
            headers=dict(address.headers),
            params=dict(address.params) or None,
            auth=address.auth,
            timeout=timeout,
            follow_redirects=False,
            transport=self._transport,
        )

    def _call[T](self, agent: RemoteAgent, call: Callable[[Client], Awaitable[T]]) -> T:
        """``call`` with the SDK's client for the agent's one interface."""
        interface = AgentInterface(
            url=agent.url, protocol_binding=agent.binding, protocol_version=agent.protocol, tenant=agent.tenant
        )
        card = AgentCard(name=agent.name, version=agent.version, supported_interfaces=[interface])

        async def run() -> T:
            async with self._http(agent.address, TIMEOUT_SECONDS) as http:
                # `polling` is what asks the agent to answer at once with a task.
                config = ClientConfig(
                    streaming=False, polling=True, httpx_client=http, supported_protocol_bindings=list(BINDINGS)
                )
                return await call(ClientFactory(config).create(card))

        return _run(run, f"the call to {agent.label} failed")


def _run[T](call: Callable[[], Awaitable[T]], problem: str) -> T:
    """``call`` on a loop of its own, any failure of the network or of the answer as a RemoteAgentError."""

    async def run() -> T:
        return await call()

    try:
        return asyncio.run(run())
    except (A2AError, httpx.HTTPError, httpx.InvalidURL) as e:
        raise RemoteAgentError(f"{problem}: {_first_line(e)}") from e
    # The SDK lets a malformed answer through as whichever of these its parsing met first.
    except (MalformedError, ValueError, LookupError, TypeError, AttributeError) as e:
        raise RemoteAgentError(f"{problem}: {_first_line(e)}") from e


def _first_line(error: Exception) -> str:
    """What went wrong, without the advice httpx adds under it."""
    return (str(error).splitlines() or [type(error).__name__])[0]


def _interface(card: AgentCard, address: RemoteAddress) -> AgentInterface:
    """The interface to call: at the address's origin unless that is fixed, 1.x before 0.3, else in the card's order.
    Raises RemoteAgentError."""
    usable: list[AgentInterface] = [i for i in card.supported_interfaces if i.protocol_binding in BINDINGS]
    if not usable:
        offered: str = ", ".join(i.protocol_binding for i in card.supported_interfaces) or "none"
        raise RemoteAgentError(f"{card.name} offers no interface over {' or '.join(BINDINGS)}. It offers: {offered}")
    own: list[AgentInterface] = [i for i in usable if address.fixed or _origin(i.url) == _origin(address.url)]
    if not own:
        raise RemoteAgentError(
            f"{card.name}'s card sends calls to {usable[0].url}, which is not at {address.url}: "
            "the token goes only there"
        )
    return next((i for i in own if i.protocol_version.startswith("1.")), own[0])


def _origin(url: str) -> tuple[str, str, int | None]:
    try:
        parts = urlsplit(url)
        port: int | None = parts.port or {"https": 443, "http": 80}.get(parts.scheme)
        return parts.scheme, parts.hostname or "", port
    except ValueError:
        return "", "", None  # no connection's URL has this origin


def _task(task: Task) -> RemoteTask:
    state: RemoteState = _STATES.get(task.status.state, "working")
    word: str = TaskState.Name(task.status.state).removeprefix("TASK_STATE_").replace("_", " ").lower()
    said, left_out = _read(task.status.message.parts)
    if state != "completed":
        return RemoteTask(task.id, state, said, word)
    answer, left_out = _read(part for artifact in task.artifacts for part in artifact.parts)
    return RemoteTask(task.id, state, answer or said, word, left_out)  # some agents answer in the status alone


def _read(parts: Iterable[Part]) -> tuple[str, tuple[str, ...]]:
    """The text of ``parts``, and what the ones that are not text are called."""
    text: list[str] = []
    left_out: list[str] = []
    for part in parts:
        kind: str | None = part.WhichOneof("content")
        if kind == "text":
            text.append(part.text)
        elif kind is not None:
            left_out.append(part.filename or part.media_type or kind)
    return "\n".join(text).strip(), tuple(left_out)
