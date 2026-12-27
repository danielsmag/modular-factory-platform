"""Who may do what. One class, so the API and every tracker ask the same rules."""

from collections.abc import Collection, Mapping
from dataclasses import dataclass, field

from mfactory_core.users.model import User


@dataclass(frozen=True, slots=True)
class Access:
    """What one user may do, from their role in the organization, their teams and their job desks."""

    user: User
    teams: Mapping[str, bool] = field(default_factory=dict)
    """The slug of each team the user is in, and whether they are its admin."""
    desk_projects: Collection[str] = frozenset()
    """The projects of every job desk the user is on, by name or through a team."""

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

    def sees(self, team: str, project: str) -> bool:
        """Whether ``project`` of ``team``, and its jobs, show. A team of "" is the whole organization."""
        return not team or self.in_team(team) or project in self.desk_projects

    def may_answer(
        self, who: Collection[str], team: str, project: str, *, author: bool | None, holds: bool = False
    ) -> bool:
        """Whether the user may answer a step of ``project``, of ``team``.

        ``who`` is the step's, and a step with none is a maintainer's. ``author`` says whether the job's issue is
        the user's own, or None for a job made by hand, whose author's step anyone who sees it answers. ``holds``
        says the job is with the user or a team of theirs, who then answer it though they do not see the project.
        """
        if self.user.org_admin:
            return True
        if not (holds or self.sees(team, project)):
            return False
        roles: set[str] = set(who) or {"maintainer"}
        if "author" in roles and author is not False:
            return True
        # "operator" is the organization's admin. Any name the platform does not know counts as a maintainer's.
        return bool(roles - {"author", "operator"})
