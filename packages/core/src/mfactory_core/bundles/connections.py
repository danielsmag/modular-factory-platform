"""Which connection a project's bundle names for a role: ``github``, or a model provider such as ``anthropic``.

Not imported by ``mfactory_core.bundles`` itself: it needs the projects loader, which needs the bundles.
"""

from pathlib import Path

from mfactory_core.projects import FOLDER, ProjectLoader, ProjectSet, Subscription

GITHUB_ROLE = "github"


class BundleConnections:
    """Answers from the home's files on each ask, so an edit to a ``bundle.yaml`` applies at once."""

    def __init__(self, home: Path, loader: ProjectLoader) -> None:
        self._home = home
        self._loader = loader

    def for_project(self, project: str, role: str) -> str | None:
        """The connection id the project's bundle names for ``role``. None: no such project, no bundle, or no entry."""
        found: ProjectSet = self._loader.load(self._home / FOLDER, self._home)
        return self._role(found, found.subscriptions.get(project), role)

    def for_repo(self, repo: str, role: str) -> str | None:
        """The same for the project that follows ``repo`` (``owner/name``, any case)."""
        found: ProjectSet = self._loader.load(self._home / FOLDER, self._home)
        wanted: str = repo.lower()
        subscription: Subscription | None = next(
            (s for s in found.subscriptions.values() if s.repo.lower() == wanted), None
        )
        return self._role(found, subscription, role)

    @staticmethod
    def _role(found: ProjectSet, subscription: Subscription | None, role: str) -> str | None:
        if subscription is None or subscription.bundle is None:
            return None
        bundle = found.bundles.bundles.get(subscription.bundle)
        return bundle.connections.get(role) if bundle else None
