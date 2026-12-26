"""The Board's tracker blocks: ``/projects/<id>/jira/boards[/<board>]``, ``…/github/issues``, ``…/issues/<n>``."""

from collections.abc import Callable
from typing import Any

from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse

from mfactory_api.viewer import Viewers
from mfactory_core.dashboard import ProjectNotFoundError
from mfactory_core.errors import FactoryError
from mfactory_core.projects import ProjectNotFoundError as SubscriptionNotFoundError
from mfactory_core.trackers import TrackerFeeds
from mfactory_core.users import Viewer


def trackers_router(feeds: TrackerFeeds, viewers: Viewers) -> APIRouter:
    """Routes that answer from ``feeds``. A failure is a 502 with a message the block shows as it is."""
    router = APIRouter(tags=["trackers"])

    def answer(viewer: Viewer, project: str, what: str, read: Callable[[], dict[str, Any]]) -> JSONResponse:
        # The page polls these routes and must never see a cached answer.
        headers: dict[str, str] = {"Cache-Control": "no-store"}
        if not viewer.sees(project):
            return JSONResponse({"error": f'no project is named "{project}"'}, status_code=404, headers=headers)
        try:
            return JSONResponse(read(), headers=headers)
        except (ProjectNotFoundError, SubscriptionNotFoundError) as e:
            return JSONResponse({"error": str(e)}, status_code=404, headers=headers)
        except FactoryError as e:
            return JSONResponse({"error": f"{what}: {e}"}, status_code=502, headers=headers)

    @router.get("/projects/{project}/github/issues")
    def github_issues(project: str, fresh: bool = False, viewer: Viewer = Depends(viewers.of)) -> JSONResponse:
        what: str = "Could not load the issues from GitHub"
        return answer(viewer, project, what, lambda: feeds.github_issues(project, fresh))

    @router.get("/projects/{project}/issues/{number:int}")
    def github_issue(
        project: str, number: int, fresh: bool = False, viewer: Viewer = Depends(viewers.of)
    ) -> JSONResponse:
        what: str = f"Could not load issue #{number} from GitHub"
        return answer(viewer, project, what, lambda: feeds.github_issue(project, number, fresh))

    @router.get("/projects/{project}/jira/boards")
    def jira_boards(project: str, fresh: bool = False, viewer: Viewer = Depends(viewers.of)) -> JSONResponse:
        what: str = "Could not list the Jira boards"
        return answer(viewer, project, what, lambda: feeds.jira_boards(project, fresh))

    @router.get("/projects/{project}/jira/boards/{board:int}")
    def jira_board(
        project: str, board: int, fresh: bool = False, viewer: Viewer = Depends(viewers.of)
    ) -> JSONResponse:
        what: str = f"Could not load board {board} from Jira"
        return answer(viewer, project, what, lambda: feeds.jira_board(project, board, fresh))

    return router
