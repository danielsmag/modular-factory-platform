"""An agent the platform does not run, reached over A2A (Agent2Agent): where it is, and how to sign in to it."""

from typing import ClassVar

from mfactory_connections.a2a import RemoteAgentError, SdkA2AClient
from mfactory_connections.base import Connection, Field, HttpGet, TestResult
from mfactory_core.endpoint import Endpoint, EndpointError, endpoint


class A2AConnection(Connection):
    conn_type: ClassVar[str] = "a2a"
    label: ClassVar[str] = "Remote agent (A2A)"
    fields: ClassVar[tuple[Field, ...]] = (
        Field(
            "url",
            "Agent URL",
            required=True,
            help="https://security.example.com. The agent's card is read from /.well-known/agent-card.json under it.",
        ),
        Field("token", "Token", secret=True, help="Sent as a bearer token, and only to this URL's own host."),
        Field("headers", "Extra headers (JSON)", secret=True, help='{"X-Api-Key": "..."}'),
    )

    def test(self, http: HttpGet) -> TestResult:
        """Reads the agent's card with the client the worker uses, which follows no redirect, so not with ``http``."""
        try:
            found: Endpoint = endpoint(self.conn_id, self._values)
            agent = SdkA2AClient().card(found.url, found.headers)
        except (EndpointError, RemoteAgentError) as e:
            return TestResult(False, str(e))
        skills: str = f"{len(agent.skills)} skill{'' if len(agent.skills) == 1 else 's'}"
        return TestResult(True, f"{agent.label} · {agent.binding} {agent.protocol} · {skills}")
