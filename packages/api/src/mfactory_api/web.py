"""The built web page, served by the API itself, so one process and one port is the whole platform.

``mfactory start`` uses it; in containers nginx serves the page instead. The cache rules are nginx's:
``index.html`` is never cached, so a new build shows at once, and the hashed files under
``assets/`` are kept for a year.
"""

from pathlib import Path
from typing import Final

from starlette.responses import Response
from starlette.staticfiles import StaticFiles
from starlette.types import Scope

INDEX: Final = "index.html"


def default_web_dir() -> Path:
    """``web/dist`` in the repository this package runs from (packages/api/src/mfactory_api → the root)."""
    return Path(__file__).resolve().parents[4] / "web" / "dist"


def is_built(folder: Path) -> bool:
    return (folder / INDEX).is_file()


class WebFiles(StaticFiles):
    """Static files with the dashboard's cache rules."""

    async def get_response(self, path: str, scope: Scope) -> Response:
        response: Response = await super().get_response(path, scope)
        immutable: bool = path.startswith("assets/")
        response.headers["Cache-Control"] = "public, max-age=31536000, immutable" if immutable else "no-store"
        return response
