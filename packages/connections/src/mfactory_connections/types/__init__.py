"""The connection types. Importing this package registers each one; a new type is a new module here."""

from mfactory_connections.types.anthropic import AnthropicConnection
from mfactory_connections.types.github import GitHubConnection
from mfactory_connections.types.github_app import GitHubAppConnection
from mfactory_connections.types.http import HttpConnection
from mfactory_connections.types.jira import JiraConnection
from mfactory_connections.types.llm import LlmConnection
from mfactory_connections.types.mcp import McpConnection
from mfactory_connections.types.slack import SlackConnection

__all__ = [
    "AnthropicConnection",
    "GitHubAppConnection",
    "GitHubConnection",
    "HttpConnection",
    "JiraConnection",
    "LlmConnection",
    "McpConnection",
    "SlackConnection",
]
