"""Which connection a project names for a role: ``github``, or a model provider such as ``anthropic``."""

from pathlib import Path

from mfactory_core.projects.loader import FOLDER, ProjectLoader
from mfactory_core.projects.model import Subscription

GITHUB_ROLE = "github"


class ProjectConnections:
    """Answers from the home's files on each ask, so an edit to a project applies at once."""

    def __init__(self, home: Path, loader: ProjectLoader) -> None:
        self._home = home
        self._loader = loader

    def for_project(self, project: str, role: str) -> str | None:
        """The connection id the project names for ``role``. None: no such project, or no entry."""
        return self._role(self._loader.load(self._home / FOLDER, self._home).subscriptions.get(project), role)

    def for_repo(self, repo: str, role: str) -> str | None:
        """The same for the project that follows ``repo`` (``owner/name``, any case)."""
        wanted: str = repo.lower()
        found = self._loader.load(self._home / FOLDER, self._home)
        return self._role(next((s for s in found.subscriptions.values() if s.repo.lower() == wanted), None), role)

    @staticmethod
    def _role(subscription: Subscription | None, role: str) -> str | None:
        return subscription.connections.get(role) if subscription else None
