"""``/api/v1/bundles``: the home's bundles, read from its files on every request so an edit shows at once."""

from pathlib import Path
from typing import Any

from fastapi import APIRouter

from mfactory_connections import ConnectionsError, ConnectionsState
from mfactory_core.bundles import Bundle, BundlePipes, BundleSet, load_bundles
from mfactory_core.pipes import PipeSet
from mfactory_core.pipes.model import BUILTIN_FILE_LABEL


def connection_exists(state: ConnectionsState | None, conn_id: str) -> bool | None:
    """Whether the connection is saved. None: it cannot be told, with no connections set up or a store that is down."""
    if state is None or state.service is None:
        return None
    try:
        return state.service.find(conn_id) is not None
    except ConnectionsError:
        return None


def bundle_json(bundle: Bundle, pipes: PipeSet, state: ConnectionsState | None = None) -> dict[str, Any]:
    return {
        "name": bundle.name,
        "description": bundle.description,
        "file": bundle.file,
        "connections": [
            {"role": role, "conn_id": conn_id, "exists": connection_exists(state, conn_id)}
            for role, conn_id in bundle.connections.items()
        ],
        "default_pipe": bundle.default_pipe,
        "projects": [{"name": name, "repo": fields["repo"]} for name, fields in bundle.projects.items()],
        "pipes": [
            {"name": pipe.name, "description": pipe.description, "file": pipe.file, "extends": pipe.extends}
            for pipe in pipes.pipelines.values()
            if pipe.file != BUILTIN_FILE_LABEL  # the built-in pipe is every project's, not the bundle's
        ],
        "pipe_problems": list(pipes.problems),
    }


def bundles_router(
    home: Path | None, state: ConnectionsState | None = None, pipes: BundlePipes | None = None
) -> APIRouter:
    router = APIRouter(prefix="/api/v1", tags=["bundles"])
    reader: BundlePipes = pipes or BundlePipes()

    @router.get("/bundles")
    def list_bundles() -> dict[str, Any]:
        found: BundleSet = load_bundles(home) if home is not None else BundleSet()
        return {
            "bundles": [bundle_json(b, reader.load(b), state) for b in found.bundles.values()],
            "problems": list(found.problems),
        }

    return router
