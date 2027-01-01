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
from mfactory_connections.jira_boards import JIRA_CONNECTION, JiraConnectionBoards, JiraConnectionTickets
from mfactory_connections.model_keys import KEY_ENV, ModelKey, ModelKeys, advice, default_key_id, needs_key
from mfactory_connections.sdk_resolver import SdkConnections
from mfactory_connections.service import Connections, ConnectionsState, Listed, build_connections, connections_state
from mfactory_connections.stores import STORE_KINDS, ConnectionStore, ReadOnlyStoreError, StoreContext
from mfactory_connections.stores.postgres import generate_key
from mfactory_connections.types import (
    A2AConnection,
    AnthropicConnection,
    GitHubAppConnection,
    GitHubConnection,
    HttpConnection,
    JiraConnection,
    LlmConnection,
    McpConnection,
    SlackConnection,
)

__all__ = [
    "CONNECTION_TYPES",
    "GITHUB_CONNECTION",
    "JIRA_CONNECTION",
    "KEY_ENV",
    "MASK",
    "STORE_KINDS",
    "A2AConnection",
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
    "JiraConnectionTickets",
    "Listed",
    "LlmConnection",
    "McpConnection",
    "ModelKey",
    "ModelKeys",
    "ReadOnlyStoreError",
    "SdkConnections",
    "SlackConnection",
    "StoreContext",
    "TestResult",
    "advice",
    "default_key_id",
    "build_connections",
    "connections_state",
    "describe_types",
    "generate_key",
    "needs_key",
]
