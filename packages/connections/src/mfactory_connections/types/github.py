"""GitHub: a token for the REST API. The platform reads followed repositories with ``github_default``."""

from typing import ClassVar

from mfactory_connections.base import Connection, Field, HttpGet, TestResult, http_test


class GitHubConnection(Connection):
    conn_type: ClassVar[str] = "github"
    label: ClassVar[str] = "GitHub"
    fields: ClassVar[tuple[Field, ...]] = (
        Field(
            "token",
            "Token",
            secret=True,
            required=True,
            help="A fine-grained token with read access to contents. An agent that names this connection can reach "
            "all that the token can, and an issue's text may steer it.",
        ),
        Field("api_url", "API URL", default="https://api.github.com", help="GitHub Enterprise: https://HOST/api/v3"),
    )

    @property
    def token(self) -> str:
        return self.value("token")

    @property
    def api_url(self) -> str:
        return self.value("api_url").rstrip("/")

    def test(self, http: HttpGet) -> TestResult:
        return http_test(
            http,
            f"{self.api_url}/user",
            {"Authorization": f"Bearer {self.token}", "Accept": "application/vnd.github+json"},
        )
