"""The Claude API: an API key, for executors and the Ask panel."""

from typing import ClassVar

from mfactory_connections.base import Connection, Field, HttpGet, TestResult, http_test


class AnthropicConnection(Connection):
    conn_type: ClassVar[str] = "anthropic"
    label: ClassVar[str] = "Anthropic (Claude API)"
    fields: ClassVar[tuple[Field, ...]] = (
        Field("api_key", "API key", secret=True, required=True),
        Field("base_url", "Base URL", default="https://api.anthropic.com"),
        Field("model", "Default model", default="claude-sonnet-5-5"),
    )

    def test(self, http: HttpGet) -> TestResult:
        headers: dict[str, str] = {"x-api-key": self.value("api_key"), "anthropic-version": "2023-06-01"}
        return http_test(http, f"{self.value('base_url').rstrip('/')}/v1/models", headers)
