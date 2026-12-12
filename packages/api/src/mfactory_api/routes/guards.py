"""What every route that writes needs, shared by the connections and the agents routes.

A write needs the header ``X-Requested-By: mfactory``. A page on another site cannot add a custom
header without the browser asking this server first (CORS), and the server allows no other origin, so
another site cannot make your browser write here. The API also answers only a local ``Host``.
"""

from fastapi import Header, HTTPException, status

WRITE_HEADER = "mfactory"


def require_write_header(x_requested_by: str | None = Header(default=None)) -> None:
    if x_requested_by != WRITE_HEADER:
        raise HTTPException(status.HTTP_403_FORBIDDEN, f"a write needs the header X-Requested-By: {WRITE_HEADER}")
