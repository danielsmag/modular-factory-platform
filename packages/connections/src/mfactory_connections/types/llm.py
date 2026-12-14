"""An LLM provider other than the default, or at another address: OpenAI, a gateway, a local model.

An agent's ``model`` is ``provider:model``. An ``llm`` connection gives the key, and the address when it is not the
provider's own, for every agent that names it (``key: <id>``) or that has no other: ``<provider>_default``.
"""

from typing import ClassVar, Final

from mfactory_connections.base import Connection, Field, HttpGet, TestResult, http_test

OPENAI_URL: Final = "https://api.openai.com/v1"


class LlmConnection(Connection):
    conn_type: ClassVar[str] = "llm"
    label: ClassVar[str] = "LLM provider (OpenAI, a gateway, a local model)"
    fields: ClassVar[tuple[Field, ...]] = (
        Field(
            "provider",
            "Provider",
            required=True,
            help="The part before the colon in an agent's model: openai in openai:gpt-5.",
        ),
        Field("api_key", "API key", secret=True, required=True, help="Any text for a local model that checks none."),
        Field(
            "base_url",
            "Base URL",
            help="Where the API is, when it is not the provider's own: a gateway, or an OpenAI-compatible server "
            "such as http://localhost:11434/v1. Empty: the provider's own address.",
        ),
    )

    @property
    def provider(self) -> str:
        return self.value("provider")

    @property
    def api_key(self) -> str:
        return self.value("api_key")

    @property
    def base_url(self) -> str:
        return self.value("base_url").rstrip("/")

    def test(self, http: HttpGet) -> TestResult:
        if self.provider == "anthropic":
            headers: dict[str, str] = {"x-api-key": self.api_key, "anthropic-version": "2023-06-01"}
            return http_test(http, f"{self.base_url or 'https://api.anthropic.com'}/v1/models", headers)
        address: str = self.base_url or (OPENAI_URL if self.provider == "openai" else "")
        if not address:
            return TestResult(False, f"{self.provider} has no address of its own to test: give a base URL")
        return http_test(http, f"{address}/models", {"Authorization": f"Bearer {self.api_key}"})
