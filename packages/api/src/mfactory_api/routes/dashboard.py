"""The dashboard's GET routes, at the root where the page asks for them."""

from collections.abc import Callable
from dataclasses import replace

from fastapi import APIRouter, Depends, HTTPException, Response

from mfactory_api.viewer import Viewers
from mfactory_core import DashboardSource, Planner, Projects, Queue
from mfactory_core.users import Viewer


def dashboard_router(
    source: DashboardSource, viewers: Viewers, problems: Callable[[], list[str]] = list
) -> APIRouter:
    """Routes that answer from ``source`` with what the viewer may see. Both are parameters, so a test passes fakes.
    ``problems`` are the platform's own, shown beside the source's."""
    router = APIRouter(tags=["dashboard"])

    def no_store(response: Response) -> None:
        # The page polls these routes and must never see a cached answer.
        response.headers["Cache-Control"] = "no-store"

    @router.get("/projects.json")
    def projects(response: Response, viewer: Viewer = Depends(viewers.of)) -> Projects:
        no_store(response)
        found: Projects = source.projects()
        unknown: set[str] = viewers.unknown_teams()
        missing: list[str] = [
            f'{row["subscription"]}: project "{row["id"]}" names the team "{row["team"]}", and there is no such team'
            for row in found.projects
            if row.get("team") in unknown and viewer.sees(row["id"])
        ]
        rows = [
            row | {"team_members": viewers.members_of(row["team"])} if row.get("team") else row
            for row in found.projects
            if viewer.sees(row["id"])
        ]
        return replace(found, projects=rows, problems=[*found.problems, *missing, *problems()])

    @router.get("/queue.json")
    def queue(response: Response, viewer: Viewer = Depends(viewers.of)) -> Queue:
        no_store(response)
        found: Queue = source.queue()
        return replace(found, rows=[row for row in found.rows if viewer.sees(row.get("project", ""))])

    @router.get("/planner.json")
    def planner(response: Response, viewer: Viewer = Depends(viewers.of)) -> Planner:
        no_store(response)
        found: Planner = source.planner()
        return replace(found, findings=[f for f in found.findings if viewer.sees(f.get("project", ""))])

    @router.get("/projects/{project}/files/{path:path}")
    def project_file(project: str, path: str, viewer: Viewer = Depends(viewers.of)) -> Response:
        """A file the project's row lists in ``files``, as plain text so the browser never runs it."""
        body: bytes | None = source.file(project, path) if viewer.sees(project) else None
        if body is None:
            raise HTTPException(status_code=404, detail=f"{project} has no file {path}")
        return Response(
            body,
            media_type="text/plain; charset=utf-8",
            headers={"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"},
        )

    return router
