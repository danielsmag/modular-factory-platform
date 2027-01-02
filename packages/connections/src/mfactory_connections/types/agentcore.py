"""An agent on Amazon Bedrock AgentCore Runtime that speaks A2A: its runtime, and how to sign in to AWS."""

from typing import ClassVar

from mfactory_connections.base import Connection, Field, HttpGet, TestResult
from mfactory_connections.types.a2a import read_card


class AgentCoreConnection(Connection):
    conn_type: ClassVar[str] = "agentcore"
    label: ClassVar[str] = "Remote agent on Amazon Bedrock AgentCore"
    fields: ClassVar[tuple[Field, ...]] = (
        Field(
            "runtime_arn",
            "Runtime ARN",
            required=True,
            help="arn:aws:bedrock-agentcore:us-west-2:123456789012:runtime/my_agent. The runtime must speak A2A and "
            "take AWS (IAM) sign-in.",
        ),
        Field("endpoint", "Endpoint", default="DEFAULT", help="The name of the runtime's endpoint."),
        Field(
            "access_key_id",
            "AWS access key id",
            help="Empty: the platform's own AWS credentials, such as its role.",
        ),
        Field("secret_access_key", "AWS secret access key", secret=True),
    )

    def test(self, http: HttpGet) -> TestResult:
        return read_card(self)
