"""``/api/v1/budgets``: what each project and the organization spent this month, and the cap on it.

What a person sees, and who may change a cap, is ``mfactory_core.budgets``'s to say.
"""

from collections.abc import Iterator
from contextlib import contextmanager
from decimal import Decimal
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Response, status
from pydantic import BaseModel

from mfactory_api.routes.guards import require_write_header
from mfactory_api.viewer import Viewers
from mfactory_core.budgets import (
    ORGANIZATION,
    BudgetError,
    BudgetNotAllowedError,
    Budgets,
    BudgetStoreError,
    budget_row,
    listing_json,
)
from mfactory_core.projects import ProjectNotFoundError
from mfactory_core.users import Viewer


class CapBody(BaseModel):
    monthly_usd: Decimal | None
    """None removes the cap."""


@contextmanager
def _answered() -> Iterator[None]:
    """A budget error as the status it means."""
    try:
        yield
    except ProjectNotFoundError as e:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(e)) from None
    except BudgetNotAllowedError as e:
        raise HTTPException(status.HTTP_403_FORBIDDEN, str(e)) from None
    except BudgetStoreError as e:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, str(e)) from None
    except BudgetError as e:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(e)) from None


def budgets_router(budgets: Budgets, viewers: Viewers) -> APIRouter:
    router = APIRouter(prefix="/api/v1", tags=["budgets"])
    write = [Depends(require_write_header)]

    @router.get("/budgets")
    def list_budgets(response: Response, viewer: Viewer = Depends(viewers.of)) -> dict[str, Any]:
        response.headers["Cache-Control"] = "no-store"
        with _answered():
            return listing_json(budgets.listing(viewer))

    @router.get("/budgets/warnings")
    def list_warnings(response: Response, viewer: Viewer = Depends(viewers.of)) -> dict[str, Any]:
        """The budgets that are reached, or are expected to be this month, for an admin of the organization."""
        response.headers["Cache-Control"] = "no-store"
        with _answered():
            return {"budgets": [budget_row(budget) for budget in budgets.warnings(viewer)]}

    @router.put("/budgets/organization", status_code=status.HTTP_204_NO_CONTENT, dependencies=write)
    def cap_organization(body: CapBody, viewer: Viewer = Depends(viewers.of)) -> None:
        with _answered():
            budgets.set_cap(viewer, ORGANIZATION, body.monthly_usd)

    @router.put("/budgets/projects/{project}", status_code=status.HTTP_204_NO_CONTENT, dependencies=write)
    def cap_project(project: str, body: CapBody, viewer: Viewer = Depends(viewers.of)) -> None:
        with _answered():
            budgets.set_cap(viewer, project, body.monthly_usd)

    return router
