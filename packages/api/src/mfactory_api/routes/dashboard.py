"""The dashboard's GET routes, at the root where the page asks for them."""

from fastapi import APIRouter, HTTPException, Response

from mfactory_core import DashboardSource, Planner, Projects, Queue


def dashboard_router(source: DashboardSource) -> APIRouter:
    """Routes that answer from ``source``. The source is a parameter, so a test passes a fake."""
    router = APIRouter(tags=["dashboard"])

    def no_store(response: Response) -> None:
        # The page polls these routes and must never see a cached answer.
        response.headers["Cache-Control"] = "no-store"

    @router.get("/projects.json")
    def projects(response: Response) -> Projects:
        no_store(response)
        return source.projects()

    @router.get("/queue.json")
    def queue(response: Response) -> Queue:
        no_store(response)
        return source.queue()

    @router.get("/planner.json")
    def planner(response: Response) -> Planner:
        no_store(response)
        return source.planner()

    @router.get("/projects/{project}/files/{path:path}")
    def project_file(project: str, path: str) -> Response:
        """A file the project's row lists in ``files``, as plain text so the browser never runs it."""
        body: bytes | None = source.file(project, path)
        if body is None:
            raise HTTPException(status_code=404, detail=f"{project} has no file {path}")
        return Response(
            body,
            media_type="text/plain; charset=utf-8",
            headers={"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"},
        )

    return router
