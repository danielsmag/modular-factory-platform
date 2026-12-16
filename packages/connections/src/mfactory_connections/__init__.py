"""Connections: named, typed credentials, kept encrypted in PostgreSQL or in a secrets manager.

A connection type is a ``Connection`` subclass in ``types/``; a store is a ``ConnectionStore``
subclass in ``stores/``. Both register themselves when defined. The platform asks ``Connections``
(``build_connections``) for a connection by id.
"""

from mfactory_connections import types as _types  # noqa: F401 - registers the connection types
from mfactory_connections.base import (
    CONNECTION_TYPES,
    MASK,
    Connection,
    ConnectionNotFoundError,
    ConnectionsError,
    Field,
    HttpGet,
    HttpResponse,
    TestResult,
    describe_types,
)
from mfactory_connections.github_app import GitHubAppTokens
from mfactory_connections.github_token import GITHUB_CONNECTION, GitHubConnectionTokens
from mfactory_connections.jira_boards import JIRA_CONNECTION, JiraConnectionBoards
from mfactory_connections.model_keys import KEY_ENV, ModelKey, ModelKeys, advice, needs_key
from mfactory_connections.service import Connections, ConnectionsState, Listed, build_connections, connections_state
from mfactory_connections.stores import STORE_KINDS, ConnectionStore, ReadOnlyStoreError, StoreContext
from mfactory_connections.stores.postgres import generate_key
from mfactory_connections.types import (
    AnthropicConnection,
    GitHubAppConnection,
    GitHubConnection,
    HttpConnection,
    JiraConnection,
    LlmConnection,
    SlackConnection,
)

__all__ = [
    "CONNECTION_TYPES",
    "GITHUB_CONNECTION",
    "JIRA_CONNECTION",
    "KEY_ENV",
    "MASK",
    "STORE_KINDS",
    "AnthropicConnection",
    "Connection",
    "ConnectionNotFoundError",
    "ConnectionStore",
    "Connections",
    "ConnectionsState",
    "ConnectionsError",
    "Field",
    "GitHubAppConnection",
    "GitHubAppTokens",
    "GitHubConnection",
    "GitHubConnectionTokens",
    "HttpConnection",
    "HttpGet",
    "HttpResponse",
    "JiraConnection",
    "JiraConnectionBoards",
    "Listed",
    "LlmConnection",
    "ModelKey",
    "ModelKeys",
    "ReadOnlyStoreError",
    "SlackConnection",
    "StoreContext",
    "TestResult",
    "advice",
    "build_connections",
    "connections_state",
    "describe_types",
    "generate_key",
    "needs_key",
]
