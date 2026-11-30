"""Responses that belong to the API itself. What the dashboard reads comes from mfactory_core."""

from pydantic import BaseModel


class HealthResponse(BaseModel):
    status: str = "ok"
    version: str
