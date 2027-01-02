"""The key a model needs: from the agent's connection, else the job's project's, else ``<provider>_default``.

An agent's ``model`` is ``provider:model``. Its key is never in ``agent.yaml``; it is looked up here, in this order:

1. the connection the agent names with ``key: <id>`` (an ``llm`` or, for Anthropic, an ``anthropic`` connection);
2. the connection the job's project names for the provider, when it names one;
3. the connection named ``<provider>_default``, such as ``anthropic_default``;
4. the provider's environment variable (``ANTHROPIC_API_KEY``, ``OPENAI_API_KEY``), as before connections existed.

A connection named in 1 or 2 that does not exist is refused: the model never quietly runs on another key.

The lookup runs at every run, so a connection changed in the web applies at once.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Final

from mfactory_connections.base import Connection, ConnectionNotFoundError, ConnectionsError
from mfactory_connections.service import ConnectionsState, Listed
from mfactory_connections.types import AnthropicConnection, LlmConnection

KEY_ENV: Final[Mapping[str, str]] = {"anthropic": "ANTHROPIC_API_KEY", "openai": "OPENAI_API_KEY"}
"""The providers that cannot be used without a key, and the environment variable each reads."""


@dataclass(frozen=True, slots=True)
class ModelKey:
    api_key: str
    base_url: str = ""
    """Where the API is. Empty: the provider's own address."""
    source: str = ""
    """Where it came from, for a message: ``connection anthropic_default``, or ``ANTHROPIC_API_KEY``."""


def default_key_id(provider: str) -> str:
    """The connection a model of ``provider`` takes its key from when the agent names none: ``anthropic_default``."""
    return f"{provider}_default"


def needs_key(provider: str) -> bool:
    """True when a model of this provider cannot run without a key. A local model, say, can."""
    return provider in KEY_ENV


def advice(provider: str) -> str:
    """What to do when there is no key for ``provider``. It says nothing of the platform's own state, so it may go on an
    issue; ``ModelKeys.advice`` also says when the connections cannot be read."""
    name: str = default_key_id(provider)
    variable: str = KEY_ENV.get(provider, f"{provider.upper()}_API_KEY")
    return f"add a connection named {name} in Settings (an llm connection, or an anthropic one), or set {variable}"


class ModelKeys:
    """Finds the key for a model. Takes the connections and the environment, so a test passes both."""

    def __init__(self, state: ConnectionsState, env: Mapping[str, str]) -> None:
        self._state = state
        self._env = env

    def find(self, provider: str, key: str | None = None, project_key: str | None = None) -> ModelKey | None:
        """The key for a model of ``provider``, for an agent that names connection ``key`` or none. None: there is none.

        ``project_key`` is the connection the job's project names for ``provider``, used when the agent names none.

        Raises ConnectionsError when ``key`` or ``project_key`` names a connection that does not exist, or that is not
        for ``provider``: a key that is named is never quietly replaced by another.
        """
        for named, who in ((key, "the agent"), (project_key, "the project")):
            if named is not None:
                found: Listed | None = self._lookup(named, wanted=True)
                if found is None:
                    raise ConnectionNotFoundError(f'{who} names the connection "{named}", which does not exist')
                return self._key(found.connection, provider)
        found = self._lookup(default_key_id(provider), wanted=False)
        if found is not None:
            return self._key(found.connection, provider)
        variable: str | None = KEY_ENV.get(provider)
        if variable and self._env.get(variable):
            return ModelKey(self._env[variable], source=variable)
        return None

    def advice(self, provider: str) -> str:
        """What to do when ``find`` gave None: repair the connections when they cannot be read, else add a key."""
        try:
            self._lookup(default_key_id(provider), wanted=True)
        except ConnectionsError as e:
            return str(e)
        return advice(provider)

    def _lookup(self, conn_id: str, *, wanted: bool) -> Listed | None:
        service = self._state.service
        if service is None:
            if wanted:
                raise ConnectionsError(f'cannot look up the connection "{conn_id}": {self._state.error or "no home"}')
            return None
        try:
            return service.find(conn_id)
        except ConnectionsError:
            if wanted:
                raise
            return None  # a store that is down is not a reason to refuse the environment's key

    @staticmethod
    def _key(connection: Connection, provider: str) -> ModelKey:
        source: str = f"connection {connection.conn_id}"
        if isinstance(connection, AnthropicConnection):
            if provider != "anthropic":
                raise ConnectionsError(f"{source} is for Anthropic, but the model is from {provider}")
            return ModelKey(connection.value("api_key"), connection.value("base_url").rstrip("/"), source)
        if isinstance(connection, LlmConnection):
            if connection.provider != provider:
                raise ConnectionsError(f"{source} is for {connection.provider}, but the model is from {provider}")
            return ModelKey(connection.api_key, connection.base_url, source)
        raise ConnectionsError(
            f"{source} is a {connection.conn_type} connection, and a model key is an llm or anthropic one"
        )
