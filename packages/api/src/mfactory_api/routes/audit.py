"""``/api/v1/audit``: who changed users, teams, desks, tokens and connections. It is only read here.

What is in it, and who may read it, is ``mfactory_core.users.AuditLog``'s to say.
"""

from typing import Any

from fastapi import APIRouter, HTTPException, Request, Response, status

from mfactory_core.users import AuditEntry, AuditError, AuditLog, AuditNotAllowedError, AuditPage


def _entry(entry: AuditEntry) -> dict[str, Any]:
    return {
        "id": entry.id,
        "at": entry.at.isoformat(),
        "username": entry.username,
        "via": entry.via,
        "action": entry.action,
        "target": entry.target,
        "detail": dict(entry.detail),
    }


def audit_router(audit: AuditLog) -> APIRouter:
    router = APIRouter(prefix="/api/v1", tags=["audit"])

    @router.get("/audit")
    def list_entries(request: Request, response: Response, before: int | None = None) -> dict[str, Any]:
        """The newest rows, or with ``before`` those older than that row."""
        response.headers["Cache-Control"] = "no-store"
        try:
            page: AuditPage = audit.page(getattr(request.state, "user", None), before)
        except AuditNotAllowedError as e:
            raise HTTPException(status.HTTP_403_FORBIDDEN, str(e)) from None
        except AuditError as e:
            raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, str(e)) from None
        return {"entries": [_entry(entry) for entry in page.entries], "older": page.older}

    return router
