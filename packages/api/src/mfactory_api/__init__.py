"""The platform API."""

from mfactory_api.app import create_app
from mfactory_api.container import Container, build_app

__all__ = ["Container", "build_app", "create_app"]
