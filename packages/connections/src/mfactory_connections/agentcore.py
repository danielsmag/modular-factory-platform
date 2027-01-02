"""Where an agent on Amazon Bedrock AgentCore Runtime is, and how to sign in to it with AWS credentials.

The address comes from the runtime's ARN. Each request is signed (SigV4) and names a session: AgentCore gives each
session its own machine, so a task is asked about in the session it was sent in.
"""

import asyncio
import re
import uuid
from collections.abc import AsyncGenerator, Awaitable, Callable, Mapping
from functools import cache
from typing import Any, Final
from urllib.parse import quote

import httpx

from mfactory_connections.a2a import RemoteAddress, RemoteAgentError

SERVICE: Final = "bedrock-agentcore"
SESSION_HEADER: Final = "X-Amzn-Bedrock-AgentCore-Runtime-Session-Id"
BUSY: Final = frozenset({409, 429})
"""The session is starting or stopping, or there are too many calls: the agent was not given the request."""
BUSY_WAITS: Final = (1.0, 2.0, 4.0)

_ARN: Final = re.compile(r"arn:aws:bedrock-agentcore:([a-z0-9-]+):\d{12}:runtime/[A-Za-z0-9_-]+")


class AgentCoreAuth(httpx.Auth):
    """Signs each request with SigV4, and sends one that met a busy session again, signed anew."""

    def __init__(
        self, credentials: Any, region: str, sleep: Callable[[float], Awaitable[None]] = asyncio.sleep
    ) -> None:
        self._credentials = credentials
        self._region = region
        self._sleep = sleep

    async def async_auth_flow(self, request: httpx.Request) -> AsyncGenerator[httpx.Request, httpx.Response]:
        await request.aread()  # the body is part of the signature
        for wait in BUSY_WAITS:
            self._sign(request)
            response: httpx.Response = yield request
            if response.status_code not in BUSY:
                return
            await self._sleep(wait)
        self._sign(request)
        yield request

    def _sign(self, request: httpx.Request) -> None:
        from botocore.auth import SigV4Auth  # noqa: PLC0415 - an optional extra
        from botocore.awsrequest import AWSRequest  # noqa: PLC0415

        # Only what no proxy changes on the way is signed.
        signed: dict[str, str] = {
            name: request.headers[name] for name in ("Content-Type", SESSION_HEADER) if name in request.headers
        }
        aws = AWSRequest(request.method, str(request.url), headers=signed, data=request.content)
        SigV4Auth(self._credentials, SERVICE, self._region).add_auth(aws)
        request.headers.update(dict(aws.headers.items()))


def agentcore_address(name: str, values: Mapping[str, str]) -> RemoteAddress:
    """The address of the ``agentcore`` connection ``name``, from its ``values``. Raises RemoteAgentError."""
    arn: str = values.get("runtime_arn", "").strip()
    match: re.Match[str] | None = _ARN.fullmatch(arn)
    if match is None:
        raise RemoteAgentError(
            f"{name}: the runtime ARN must look like arn:aws:bedrock-agentcore:us-west-2:123456789012:runtime/my_agent"
        )
    region: str = match.group(1)
    credentials: Any = _credentials(name, values)
    # For a call that is no run's, such as reading the card. AgentCore refuses a session to another caller than its
    # first, so each caller has its own.
    session = str(uuid.uuid5(uuid.NAMESPACE_URL, f"{arn} {credentials.access_key}"))
    return RemoteAddress(
        url=f"https://{SERVICE}.{region}.amazonaws.com/runtimes/{quote(arn, safe='')}/invocations/",
        headers={SESSION_HEADER: session},
        secrets=tuple(secret for secret in (credentials.secret_key, credentials.token) if secret),
        auth=AgentCoreAuth(credentials, region),
        params={"qualifier": values.get("endpoint", "").strip() or "DEFAULT"},
        session_header=SESSION_HEADER,
        fixed=True,
    )


def _credentials(name: str, values: Mapping[str, str]) -> Any:
    """The connection's own access key, else what the usual AWS chain finds now."""
    try:
        from botocore.credentials import Credentials  # noqa: PLC0415 - an optional extra
        from botocore.exceptions import BotoCoreError  # noqa: PLC0415
    except ImportError:
        raise RemoteAgentError(f"{name}: signing in to AWS needs boto3: install mfactory-connections[aws]") from None
    key: str = values.get("access_key_id", "").strip()
    secret: str = values.get("secret_access_key", "").strip()
    if bool(key) != bool(secret):
        raise RemoteAgentError(f"{name}: give both the access key id and the secret access key, or neither")
    if key:
        return Credentials(key, secret).get_frozen_credentials()
    try:
        found: Any = _session().get_credentials()
        if found is not None:
            return found.get_frozen_credentials()
    except BotoCoreError as e:
        raise RemoteAgentError(f"{name}: cannot sign in to AWS: {e}") from e
    raise RemoteAgentError(f"{name}: no AWS credentials: fill in an access key, or give the platform a role")


@cache
def _session() -> Any:
    """One for the process: it keeps a role's credentials until they expire."""
    from botocore.session import Session  # noqa: PLC0415 - an optional extra

    return Session()
