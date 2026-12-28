"""``/api/v1/policies``: the home's policies, and what they mean for one agent. Read-only: the files are edited in the
home."""

from collections.abc import Callable
from typing import Any

from fastapi import APIRouter, HTTPException, Response, status

from mfactory_agents import AgentNotFoundError
from mfactory_agents.policy_view import PolicyReport
from mfactory_core.errors import FactoryError


def policies_router(report: Callable[[], PolicyReport]) -> APIRouter:
    router = APIRouter(prefix="/api/v1", tags=["policies"])

    def read(answer: Callable[[PolicyReport], dict[str, Any]], response: Response) -> dict[str, Any]:
        response.headers["Cache-Control"] = "no-store"
        try:
            return answer(report())
        except AgentNotFoundError as e:
            raise HTTPException(status.HTTP_404_NOT_FOUND, str(e)) from None
        except FactoryError as e:  # such as a wrong platform.toml
            raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, str(e)) from None

    @router.get("/policies")
    def list_policies(response: Response) -> dict[str, Any]:
        return read(PolicyReport.listing, response)

    @router.get("/policies/agents/{name}")
    def agent_policies(name: str, response: Response) -> dict[str, Any]:
        return read(lambda found: found.agent(name), response)

    return router
