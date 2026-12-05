"""``/api/v1/connections``: list, add, edit, delete and test connections from the web's Settings page.

These are the dashboard's first routes that write (plan D6), so they are guarded:

- the API answers only a local ``Host``, as every route does;
- a write needs the header ``X-Requested-By: mfactory``. A page on another site cannot add a custom
  header without the browser asking this server first (CORS), and the server allows no other origin,
  so another site cannot make your browser write here;
- secret values go in and never come out: every answer masks them as ``***``, and ``***`` sent back
  in an edit keeps the stored value.
"""

from dataclasses import dataclass
from typing import Any

from fastapi import APIRouter, Depends, Header, HTTPException, Response, status
from pydantic import BaseModel, Field

from mfactory_connections import (
    CONNECTION_TYPES,
    Connection,
    ConnectionNotFoundError,
    Connections,
    ConnectionsError,
    ReadOnlyStoreError,
    describe_types,
)

WRITE_HEADER = "mfactory"


@dataclass(frozen=True, slots=True)
class ConnectionsState:
    """The service, or why there is none: no home repository, or a store that cannot start."""

    service: Connections | None
    error: str | None = None


class NewConnection(BaseModel):
    conn_id: str
    conn_type: str
    description: str = ""
    values: dict[str, str] = Field(default_factory=dict)
    store: str | None = None


class ConnectionEdit(BaseModel):
    description: str | None = None
    values: dict[str, str] = Field(default_factory=dict)


def _require_write_header(x_requested_by: str | None = Header(default=None)) -> None:
    if x_requested_by != WRITE_HEADER:
        raise HTTPException(status.HTTP_403_FORBIDDEN, f"a write needs the header X-Requested-By: {WRITE_HEADER}")


def _fail(error: ConnectionsError) -> HTTPException:
    if isinstance(error, ConnectionNotFoundError):
        return HTTPException(status.HTTP_404_NOT_FOUND, str(error))
    if isinstance(error, ReadOnlyStoreError):
        return HTTPException(status.HTTP_409_CONFLICT, str(error))
    return HTTPException(status.HTTP_400_BAD_REQUEST, str(error))


def connections_router(state: ConnectionsState) -> APIRouter:
    router = APIRouter(prefix="/api/v1/connections", tags=["connections"])
    write = [Depends(_require_write_header)]

    def service() -> Connections:
        if state.service is None:
            raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, state.error or "connections are not set up")
        return state.service

    @router.get("")
    def list_connections(response: Response) -> dict[str, Any]:
        response.headers["Cache-Control"] = "no-store"
        if state.service is None:
            return {
                "configured": False,
                "error": state.error,
                "connections": [],
                "stores": [],
                "default": None,
                "types": describe_types(),
            }
        try:
            listed = state.service.list()
        except ConnectionsError as e:
            listed, error = [], str(e)
        else:
            error = None
        return {
            "configured": True,
            "error": error,
            "connections": [item.connection.public() | {"store": item.store} for item in listed],
            "stores": [{"kind": k, "label": label, "writable": w} for k, label, w in state.service.stores],
            "default": state.service.default,
            "types": describe_types(),
        }

    @router.post("", status_code=status.HTTP_201_CREATED, dependencies=write)
    def add(body: NewConnection) -> dict[str, Any]:
        connections: Connections = service()
        kind: type[Connection] | None = CONNECTION_TYPES.get(body.conn_type)
        if kind is None:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, f'"{body.conn_type}" is not a connection type')
        try:
            target: str = body.store or connections.default
            existing = connections.find(body.conn_id)
            if existing is not None and existing.store == target:
                raise HTTPException(status.HTTP_409_CONFLICT, f'"{body.conn_id}" is already in {target}')
            connection: Connection = kind(body.conn_id, body.values, description=body.description)
            saved: str = connections.save(connection, target)
        except ConnectionsError as e:
            raise _fail(e) from e
        return connection.public() | {"store": saved}

    @router.put("/{conn_id}", dependencies=write)
    def edit(conn_id: str, body: ConnectionEdit) -> dict[str, Any]:
        connections: Connections = service()
        try:
            found = connections.find(conn_id)
            if found is None:
                raise ConnectionNotFoundError(f'no connection "{conn_id}"')
            changed: Connection = found.connection.with_values(body.values)
            if body.description is not None:
                changed.description = body.description
            connections.save(changed, found.store)
        except ConnectionsError as e:
            raise _fail(e) from e
        return changed.public() | {"store": found.store}

    @router.delete("/{conn_id}", status_code=status.HTTP_204_NO_CONTENT, dependencies=write)
    def delete(conn_id: str, store: str | None = None) -> None:
        try:
            service().delete(conn_id, store)
        except ConnectionsError as e:
            raise _fail(e) from e

    @router.post("/{conn_id}/test", dependencies=write)
    def test(conn_id: str) -> dict[str, Any]:
        try:
            result = service().test(conn_id)
        except ConnectionsError as e:
            raise _fail(e) from e
        return {"ok": result.ok, "message": result.message}

    return router
