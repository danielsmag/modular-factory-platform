"""What the signed-in user may see and do, for the routes that show projects and jobs."""

from collections.abc import Collection

from fastapi import HTTPException, Request, status

from mfactory_core import DashboardSource
from mfactory_core.users import People, Team, User, UserStoreError, Viewer


class Viewers:
    def __init__(self, people: People | None, source: DashboardSource) -> None:
        self._people = people
        self._source = source

    def of(self, request: Request) -> Viewer:
        """A dependency: who is asking. The router's guard has put the user on the request."""
        try:
            return self.of_user(getattr(request.state, "user", None))
        except UserStoreError as e:
            raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, str(e)) from None

    def of_user(self, user: User | None) -> Viewer:
        """What ``user`` sees. None, or sign-in off: everything. Raises UserStoreError."""
        if self._people is None or user is None:
            return Viewer(teams=self._source.project_teams())  # nothing is hidden: the teams are only shown
        access = self._people.access(user)
        return Viewer(access, self._people.profile(user).accounts, self._source.project_teams())

    def assignable(self, project: str, holding: Collection[str] = ()) -> list[User]:
        """The users a job of ``project``, which the ``holding`` teams have, may be assigned to. Empty with sign-in
        off. Raises UserStoreError."""
        if self._people is None:
            return []
        team: str = (self._source.project_teams() or {}).get(project, "")
        return self._people.who_sees(team, project, holding)

    def assignable_teams(self) -> list[Team]:
        """The teams a job may be assigned to. Empty with sign-in off. Raises UserStoreError."""
        return [] if self._people is None else self._people.all_teams()

    def project_teams(self) -> dict[str, str]:
        """The team that owns each project, "" for none."""
        return self._source.project_teams() or {}

    def names(self) -> dict[str, str]:
        """The name of each user and team that can hold a job, by how the job writes it. Empty with sign-in off, or
        when it cannot be told."""
        if self._people is None:
            return {}
        try:
            return self._people.names()
        except UserStoreError:
            return {}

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
