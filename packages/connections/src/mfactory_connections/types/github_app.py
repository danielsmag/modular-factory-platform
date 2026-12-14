"""GitHub App: the platform signs in as an App installed on the followed repositories, not as a person.

An organization that allows Apps but not personal tokens needs this. Comments the platform writes then
come from ``<app>[bot]``. Use it as ``github_default`` in place of a ``github`` connection.
"""

from typing import ClassVar

from mfactory_connections.base import Connection, Field, HttpGet, TestResult
from mfactory_connections.github_app import GitHubAppTokens
from mfactory_core.github import GitHubError


class GitHubAppConnection(Connection):
    conn_type: ClassVar[str] = "github_app"
    label: ClassVar[str] = "GitHub App"
    fields: ClassVar[tuple[Field, ...]] = (
        Field("app_id", "App ID", required=True, help="Shown on the App's settings page in GitHub."),
        Field(
            "private_key",
            "Private key",
            secret=True,
            required=True,
            multiline=True,
            help="The whole text of the .pem file the App's settings page generates.",
        ),
        Field("api_url", "API URL", default="https://api.github.com", help="GitHub Enterprise: https://HOST/api/v3"),
    )

    @property
    def app_id(self) -> str:
        return self.value("app_id").strip()

    @property
    def private_key(self) -> str:
        return self.value("private_key")

    @property
    def api_url(self) -> str:
        return self.value("api_url").rstrip("/")

    def tokens(self, http: HttpGet) -> GitHubAppTokens:
        """Raises GitHubError when the private key is not a PEM RSA key."""
        return GitHubAppTokens(self.app_id, self.private_key, self.api_url, http=http)

    def test(self, http: HttpGet) -> TestResult:
        try:
            owners: list[str] = self.tokens(http).installations()
        except GitHubError as e:
            return TestResult(False, str(e))
        if not owners:
            return TestResult(False, f"App {self.app_id} is installed nowhere: install it on the repos to follow")
        return TestResult(True, f"App {self.app_id} is installed on {', '.join(owners)}")
