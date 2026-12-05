"""The composition root: a ``dependency-injector`` container that builds the object graph.

Providers say what is built from what. ``dashboard_source`` picks what the dashboard reads: the
projects a home repository follows (``MFACTORY_HOME``), one repository (``MFACTORY_API_REPO``), or an
empty workspace. The store's source will
plug in there and nowhere else. Tests keep the graph and swap one
provider: ``container.source.override(providers.Object(fake))``.
"""

from collections.abc import Mapping

from dependency_injector import containers, providers
from fastapi import FastAPI

from mfactory_api.app import create_app
from mfactory_api.routes.dashboard import dashboard_router
from mfactory_api.routes.v1 import v1_router
from mfactory_api.version import package_version
from mfactory_core import DashboardSource, EmptyDashboardSource, RepoDashboardSource, Settings
from mfactory_core.home_source import build_home_source


def dashboard_source(settings: Settings, env: Mapping[str, str]) -> DashboardSource:
    """The home repository ``MFACTORY_HOME`` names, else the repository ``MFACTORY_API_REPO`` names, else nothing."""
    if settings.home is not None:
        return build_home_source(settings.home, env)
    if settings.repo is not None:
        return RepoDashboardSource(settings.repo, env)
    return EmptyDashboardSource()


class Container(containers.DeclarativeContainer):
    env = providers.Dependency(instance_of=Mapping)

    settings = providers.Singleton(Settings.from_env, env)
    source = providers.Singleton(dashboard_source, settings=settings, env=env)
    version = providers.Callable(package_version)

    dashboard = providers.Singleton(dashboard_router, source=source)
    v1 = providers.Singleton(v1_router, version=version)

    app = providers.Singleton(create_app, settings=settings, routers=providers.List(dashboard, v1))


def build_app(env: Mapping[str, str]) -> FastAPI:
    """Build the app from an environment mapping (``os.environ`` in production)."""
    app: FastAPI = Container(env=env).app()
    return app
