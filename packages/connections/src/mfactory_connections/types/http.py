"""A generic HTTP service: a base URL, and a login and password or a token, as Airflow's ``http`` type."""

import base64
import json
from typing import ClassVar

from mfactory_connections.base import Connection, ConnectionsError, Field, HttpGet, TestResult, http_test


class HttpConnection(Connection):
    conn_type: ClassVar[str] = "http"
    label: ClassVar[str] = "HTTP"
    fields: ClassVar[tuple[Field, ...]] = (
        Field("host", "Base URL", required=True, help="https://api.example.com"),
        Field("login", "Login"),
        Field("password", "Password or token", secret=True),
        Field("headers", "Extra headers (JSON)", secret=True, help='{"X-Api-Key": "..."}'),
    )

    def headers(self) -> dict[str, str]:
        """Basic auth when there is a login, a bearer token when there is only a password, plus the extra headers."""
        out: dict[str, str] = {}
        login, password = self.value("login"), self.value("password")
        if login:
            out["Authorization"] = "Basic " + base64.b64encode(f"{login}:{password}".encode()).decode()
        elif password:
            out["Authorization"] = f"Bearer {password}"
        if self.value("headers"):
            try:
                extra: object = json.loads(self.value("headers"))
            except json.JSONDecodeError as e:
                raise ConnectionsError(f"{self.conn_id}: headers is not JSON: {e}") from e
            if not isinstance(extra, dict):
                raise ConnectionsError(f"{self.conn_id}: headers must be a JSON object")
            out |= {str(k): str(v) for k, v in extra.items()}
        return out

    def test(self, http: HttpGet) -> TestResult:
        return http_test(http, self.value("host"), self.headers())
