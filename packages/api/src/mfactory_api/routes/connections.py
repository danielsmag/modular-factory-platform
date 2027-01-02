"""``/api/v1/connections``: list, add, edit, delete and test connections from the web's Settings page.

These are the dashboard's first routes that write (plan D6), so they are guarded: a write needs the
header ``X-Requested-By: mfactory`` (see ``guards.py``), and secret values go in and never come out:
every answer masks them as ``***``, and ``***`` sent back in an edit keeps the stored value. Each change is written to
the audit log, which names the fields that changed.
"""

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel, Field

from mfactory_api.routes.guards import require_write_header
from mfactory_connections import (
    CONNECTION_TYPES,
    Connection,
    ConnectionNotFoundError,
    Connections,
    ConnectionsError,
    ConnectionsState,
    ReadOnlyStoreError,
    describe_types,
)
from mfactory_core.users import AuditLog, User


class NewConnection(BaseModel):
    conn_id: str
    conn_type: str
    description: str = ""
    values: dict[str, str] = Field(default_factory=dict)
    store: str | None = None


class ConnectionEdit(BaseModel):
    description: str | None = None
    values: dict[str, str] = Field(default_factory=dict)


def _fail(error: ConnectionsError) -> HTTPException:
    if isinstance(error, ConnectionNotFoundError):
        return HTTPException(status.HTTP_404_NOT_FOUND, str(error))
    if isinstance(error, ReadOnlyStoreError):
        return HTTPException(status.HTTP_409_CONFLICT, str(error))
    return HTTPException(status.HTTP_400_BAD_REQUEST, str(error))


def _asking(request: Request) -> User | None:
    """Who asks, None with sign-in off. The router's guard has put the user on the request."""
    return getattr(request.state, "user", None)


def connections_router(state: ConnectionsState, audit: AuditLog) -> APIRouter:
    router = APIRouter(prefix="/api/v1/connections", tags=["connections"])
    write = [Depends(require_write_header)]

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
    def add(body: NewConnection, by: User | None = Depends(_asking)) -> dict[str, Any]:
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
        audit.record(by, "connection.add", connection.conn_id, {"type": connection.conn_type, "store": saved})
        return connection.public() | {"store": saved}

    @router.put("/{conn_id}", dependencies=write)
    def edit(conn_id: str, body: ConnectionEdit, by: User | None = Depends(_asking)) -> dict[str, Any]:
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
        if names := changed.changed_from(found.connection):
            audit.record(by, "connection.change", conn_id, {"changed": names, "store": found.store})
        return changed.public() | {"store": found.store}

    @router.delete("/{conn_id}", status_code=status.HTTP_204_NO_CONTENT, dependencies=write)
    def delete(conn_id: str, store: str | None = None, by: User | None = Depends(_asking)) -> None:
        try:
            deleted: str = service().delete(conn_id, store)
        except ConnectionsError as e:
            raise _fail(e) from e
        audit.record(by, "connection.remove", conn_id, {"store": deleted})

    @router.post("/{conn_id}/test", dependencies=write)
    def test(conn_id: str) -> dict[str, Any]:
        try:
            result = service().test(conn_id)
        except ConnectionsError as e:
            raise _fail(e) from e
        return {"ok": result.ok, "message": result.message}

    return router
