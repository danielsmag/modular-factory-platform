"""The address of a remote agent, from whichever type of connection names it."""

from collections.abc import Callable, Mapping
from typing import Final

from mfactory_connections.a2a import RemoteAddress, RemoteAgentError
from mfactory_connections.agentcore import agentcore_address
from mfactory_core.endpoint import Endpoint, EndpointError, endpoint


def _a2a_address(name: str, values: Mapping[str, str]) -> RemoteAddress:
    try:
        found: Endpoint = endpoint(name, values)
    except EndpointError as e:
        raise RemoteAgentError(str(e)) from e
    return RemoteAddress(found.url, found.headers, found.secrets)


_ADDRESSES: Final[Mapping[str, Callable[[str, Mapping[str, str]], RemoteAddress]]] = {
    "a2a": _a2a_address,
    "agentcore": agentcore_address,
}


def remote_address(conn_id: str, conn_type: str, values: Mapping[str, str]) -> RemoteAddress:
    """Where the agent of a connection is and how to sign in to it, good for a few calls. Raises RemoteAgentError."""
    read = _ADDRESSES.get(conn_type)
    if read is None:
        raise RemoteAgentError(f'the connection "{conn_id}" is of type {conn_type}, not {" or ".join(_ADDRESSES)}')
    return read(conn_id, values)
