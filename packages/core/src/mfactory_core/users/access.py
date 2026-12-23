"""Who may do what. One class, so the API and every tracker ask the same rules."""

from collections.abc import Mapping
from dataclasses import dataclass, field

from mfactory_core.users.model import User


@dataclass(frozen=True, slots=True)
class Access:
    """What one user may do, from their role in the organization and in its teams."""

    user: User
    teams: Mapping[str, bool] = field(default_factory=dict)
    """The slug of each team the user is in, and whether they are its admin."""

    @property
    def manages_people(self) -> bool:
        """Make users and teams, disable a user, reset a password."""
        return self.user.org_admin

    def in_team(self, slug: str) -> bool:
        return self.user.org_admin or slug in self.teams

    def manages_team(self, slug: str) -> bool:
        """Add and remove the team's members, and name its admins."""
        return self.user.org_admin or self.teams.get(slug, False)

    @property
    def manages_a_team(self) -> bool:
        return self.user.org_admin or any(self.teams.values())
