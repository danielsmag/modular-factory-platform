"""The composition root: a ``dependency-injector`` container that builds the object graph.

Providers say what is built from what. When core and the store exist, the real
``DashboardSource`` replaces ``source`` here and nowhere else. Tests keep the graph and swap one
provider: ``container.source.override(providers.Object(fake))``.
"""

from collections.abc import Mapping

from dependency_injector import containers, providers
from fastapi import FastAPI

from mfactory_api.app import create_app
from mfactory_api.routes.dashboard import dashboard_router
from mfactory_api.routes.v1 import v1_router
from mfactory_api.version import package_version
from mfactory_core import EmptyDashboardSource, Settings


class Container(containers.DeclarativeContainer):
    env = providers.Dependency(instance_of=Mapping)

    settings = providers.Singleton(Settings.from_env, env)
    source = providers.Singleton(EmptyDashboardSource)
    version = providers.Callable(package_version)

    dashboard = providers.Singleton(dashboard_router, source=source)
    v1 = providers.Singleton(v1_router, version=version)

    app = providers.Singleton(create_app, settings=settings, routers=providers.List(dashboard, v1))


def build_app(env: Mapping[str, str]) -> FastAPI:
    """Build the app from an environment mapping (``os.environ`` in production)."""
    app: FastAPI = Container(env=env).app()
    return app
