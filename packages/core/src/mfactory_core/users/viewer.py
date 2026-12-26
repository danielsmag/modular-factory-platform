"""What one person may see of the projects and jobs, asked by the page's routes and the MCP tools."""

from collections.abc import Mapping
from dataclasses import dataclass, field

from mfactory_core.users.access import Access
from mfactory_core.users.model import User


@dataclass(frozen=True, slots=True)
class Viewer:
    """Who is asking. ``access`` is None with sign-in off, and then everything is open."""

    access: Access | None = None
    accounts: Mapping[str, str] = field(default_factory=dict)
    teams: Mapping[str, str] | None = None
    """Each project's team. None: the projects have no teams."""

    @property
    def user(self) -> User | None:
        return None if self.access is None else self.access.user

    def team_of(self, project: str) -> str:
        return (self.teams or {}).get(project, "")

    def sees(self, project: str) -> bool:
        if self.access is None or self.access.user.org_admin or self.teams is None:
            return True
        # A project the home no longer has may have been any team's: only the organization's admin sees it.
        return project in self.teams and self.access.sees(self.teams[project], project)

    def projects(self) -> list[str] | None:
        """The only projects whose jobs show, or None for all of them."""
        if self.access is None or self.access.user.org_admin or self.teams is None:
            return None
        return [project for project in self.teams if self.sees(project)]
