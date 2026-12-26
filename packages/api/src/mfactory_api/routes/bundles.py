"""``/api/v1/bundles``: the home's bundles, read from its files on every request so an edit shows at once."""

from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Response

from mfactory_api.viewer import Viewers
from mfactory_connections import ConnectionsError, ConnectionsState
from mfactory_core.bundles import Bundle, BundlePipes, BundleSet, load_bundles
from mfactory_core.bundles.files import list_files, read_file
from mfactory_core.pipes import PipeSet
from mfactory_core.pipes.model import BUILTIN_FILE_LABEL
from mfactory_core.users import Viewer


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
        "folder": bundle.file.rpartition("/")[0],
        "files": [{"path": f.path, "size": f.size} for f in list_files(bundle)],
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


def shows(viewer: Viewer, bundle: Bundle) -> bool:
    """Whether the viewer sees one of the bundle's projects. A bundle with none is the organization admin's."""
    return viewer.projects() is None or any(viewer.sees(name) for name in bundle.projects)


def bundles_router(
    home: Path | None,
    viewers: Viewers,
    state: ConnectionsState | None = None,
    pipes: BundlePipes | None = None,
) -> APIRouter:
    router = APIRouter(prefix="/api/v1", tags=["bundles"])
    reader: BundlePipes = pipes or BundlePipes()

    def with_team(project: dict[str, str], viewer: Viewer) -> dict[str, Any]:
        team: str = viewer.team_of(project["name"])
        return project | {"team": team, "team_members": viewers.members_of(team)}

    @router.get("/bundles")
    def list_bundles(viewer: Viewer = Depends(viewers.of)) -> dict[str, Any]:
        found: BundleSet = load_bundles(home) if home is not None else BundleSet()
        shown: list[dict[str, Any]] = []
        for bundle in found.bundles.values():
            if shows(viewer, bundle):
                row: dict[str, Any] = bundle_json(bundle, reader.load(bundle), state)
                row["projects"] = [with_team(p, viewer) for p in row["projects"] if viewer.sees(p["name"])]
                shown.append(row)
        return {
            "bundles": shown,
            "problems": list(found.problems),
        }

    @router.get("/bundles/{name}/files/{path:path}")
    def bundle_file(name: str, path: str, viewer: Viewer = Depends(viewers.of)) -> Response:
        """A file of the bundle's folder as plain text, so the browser never runs it."""
        found: BundleSet = load_bundles(home) if home is not None else BundleSet()
        bundle: Bundle | None = found.bundles.get(name)
        if bundle is not None and not shows(viewer, bundle):
            bundle = None
        body: bytes | None = read_file(bundle, path) if bundle is not None else None
        if body is None:
            raise HTTPException(status_code=404, detail=f"bundle {name} has no file {path}")
        return Response(
            body,
            media_type="text/plain; charset=utf-8",
            headers={"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"},
        )

    return router
