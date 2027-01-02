"""An agent the platform does not run, reached over A2A (Agent2Agent): where it is, and how to sign in to it."""

from typing import ClassVar

from mfactory_connections.a2a import RemoteAgentError, SdkA2AClient
from mfactory_connections.base import Connection, Field, HttpGet, TestResult
from mfactory_connections.remote_address import remote_address


def read_card(connection: Connection) -> TestResult:
    """Reads the agent's card with the client the worker uses, which signs in as it does and follows no redirect."""
    try:
        values: dict[str, str] = connection.to_record()["values"]
        agent = SdkA2AClient().card(remote_address(connection.conn_id, connection.conn_type, values))
    except RemoteAgentError as e:
        return TestResult(False, str(e))
    skills: str = f"{len(agent.skills)} skill{'' if len(agent.skills) == 1 else 's'}"
    return TestResult(True, f"{agent.label} · {agent.binding} {agent.protocol} · {skills}")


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
        return read_card(self)
