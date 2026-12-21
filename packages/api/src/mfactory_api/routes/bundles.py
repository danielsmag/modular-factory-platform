"""``/api/v1/bundles``: the home's bundles, read from its files on every request so an edit shows at once."""

from pathlib import Path
from typing import Any

from fastapi import APIRouter

from mfactory_core.bundles import Bundle, BundleSet, load_bundles


def bundle_json(bundle: Bundle) -> dict[str, Any]:
    return {
        "name": bundle.name,
        "description": bundle.description,
        "file": bundle.file,
        "connections": dict(bundle.connections),
        "default_pipe": bundle.default_pipe,
        "projects": [{"name": name, "repo": fields["repo"]} for name, fields in bundle.projects.items()],
    }


def bundles_router(home: Path | None) -> APIRouter:
    router = APIRouter(prefix="/api/v1", tags=["bundles"])

    @router.get("/bundles")
    def list_bundles() -> dict[str, Any]:
        found: BundleSet = load_bundles(home) if home is not None else BundleSet()
        return {"bundles": [bundle_json(b) for b in found.bundles.values()], "problems": list(found.problems)}

    return router
