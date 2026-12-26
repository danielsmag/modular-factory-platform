"""What the signed-in user may see and do, for the routes that show projects and jobs."""

from collections.abc import Mapping
from dataclasses import dataclass, field

from fastapi import HTTPException, Request, status

from mfactory_core import DashboardSource
from mfactory_core.users import Access, People, User, UserStoreError


@dataclass(frozen=True, slots=True)
class Viewer:
    """One request's user. ``access`` is None with sign-in off, and then everything is open."""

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
        return project in self.teams and self.access.sees(self.teams[project])

    def projects(self) -> list[str] | None:
        """The only projects whose jobs show, or None for all of them."""
        if self.access is None or self.access.user.org_admin or self.teams is None:
            return None
        return [project for project in self.teams if self.sees(project)]


class Viewers:
    def __init__(self, people: People | None, source: DashboardSource) -> None:
        self._people = people
        self._source = source

    def of(self, request: Request) -> Viewer:
        """A dependency: who is asking. The router's guard has put the user on the request."""
        user: User | None = getattr(request.state, "user", None)
        if self._people is None or user is None:
            return Viewer(teams=self._source.project_teams())  # nothing is hidden: the teams are only shown
        try:
            profile = self._people.profile(user)
        except UserStoreError as e:
            raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, str(e)) from None
        return Viewer(Access(user, profile.teams), profile.accounts, self._source.project_teams())

    def members_of(self, team: str) -> list[str]:
        """The names of a team's members. Empty with sign-in off, for no team, or when it cannot be told."""
        if self._people is None or not team:
            return []
        try:
            return self._people.team_names(team)
        except UserStoreError:
            return []

    def unknown_teams(self) -> set[str]:
        """The team ids projects name that no team has. Empty with sign-in off, or when it cannot be told."""
        if self._people is None:
            return set()
        try:
            known: set[str] = self._people.team_slugs()
        except UserStoreError:
            return set()
        return {team for team in (self._source.project_teams() or {}).values() if team and team not in known}
