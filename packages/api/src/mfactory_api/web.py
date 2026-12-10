"""The built web page, served by the API itself, so one process and one port is the whole platform.

The image sets ``MFACTORY_API_WEB_DIR`` to the build it holds. ``index.html`` is never cached, so a
new build shows at once, and the hashed files under ``assets/`` are kept for a year.
"""

from starlette.responses import Response
from starlette.staticfiles import StaticFiles
from starlette.types import Scope


class WebFiles(StaticFiles):
    """Static files with the dashboard's cache rules."""

    async def get_response(self, path: str, scope: Scope) -> Response:
        response: Response = await super().get_response(path, scope)
        immutable: bool = path.startswith("assets/")
        response.headers["Cache-Control"] = "public, max-age=31536000, immutable" if immutable else "no-store"
        return response
