"""Who may do what. One class, so the API and every tracker ask the same rules."""

from collections.abc import Collection, Mapping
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

    def sees(self, team: str) -> bool:
        """Whether a project of ``team``, and its jobs, show. "" is a project of the whole organization."""
        return not team or self.in_team(team)

    def may_answer(self, who: Collection[str], team: str, *, author: bool | None) -> bool:
        """Whether the user may answer a step of a project of ``team``.

        ``who`` is the step's, and a step with none is a maintainer's. ``author`` says whether the job's issue is
        the user's own, or None for a job made by hand, whose author's step anyone who sees it answers.
        """
        if self.user.org_admin:
            return True
        if not self.sees(team):
            return False
        roles: set[str] = set(who) or {"maintainer"}
        if "author" in roles and author is not False:
            return True
        # "operator" is the organization's admin. Any name the platform does not know counts as a maintainer's.
        return bool(roles - {"author", "operator"})
