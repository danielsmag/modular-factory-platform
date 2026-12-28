"""Jira Cloud: a site URL, an account email and an API token."""

import base64
from typing import ClassVar

from mfactory_connections.base import Connection, Field, HttpGet, TestResult, http_test


class JiraConnection(Connection):
    conn_type: ClassVar[str] = "jira"
    label: ClassVar[str] = "Jira"
    fields: ClassVar[tuple[Field, ...]] = (
        Field("url", "Site URL", required=True, help="https://acme.atlassian.net"),
        Field("email", "Account email", required=True),
        Field(
            "token",
            "API token",
            secret=True,
            required=True,
            help="An agent that names this connection can reach all that the account can.",
        ),
    )

    def headers(self) -> dict[str, str]:
        basic: str = base64.b64encode(f"{self.value('email')}:{self.value('token')}".encode()).decode()
        return {"Authorization": f"Basic {basic}", "Accept": "application/json"}

    def test(self, http: HttpGet) -> TestResult:
        return http_test(http, f"{self.value('url').rstrip('/')}/rest/api/3/myself", self.headers())
