"""What one person may see of the projects and jobs, asked by the page's routes and the MCP tools."""

from collections.abc import Collection, Mapping
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from mfactory_core.users.access import Access
from mfactory_core.users.model import User, team_holder

if TYPE_CHECKING:
    from mfactory_core.jobs.model import Job
    from mfactory_core.users.people import People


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

    def holders(self) -> list[str]:
        """What a job held by the viewer is held by: their username, and each of their teams. Empty with sign-in off."""
        if self.access is None:
            return []
        return [self.access.user.username, *(team_holder(slug) for slug in self.access.teams)]

    def holders_on(self, desk_teams: Collection[str]) -> list[str]:
        """The teams of a desk whose jobs the viewer sees there, whatever the jobs' projects: those they are in, or all
        of them for the organization's admin. Being on a desk with a team does not open that team's jobs."""
        if self.access is None:
            return []
        return [team_holder(slug) for slug in desk_teams if self.access.in_team(slug)]

    def holds(self, job: "Job") -> bool:
        """Whether the job is with the viewer or a team of theirs: assigned to them, or waiting for them."""
        holders: list[str] = self.holders()
        return job.assignee in holders or job.waiting_for in holders

    def sees_job(self, job: "Job") -> bool:
        """A job of a project the viewer sees, or one that is with them, whatever its project."""
        return self.sees(job.project) or self.holds(job)

    def projects(self) -> list[str] | None:
        """The only projects whose jobs show (and the jobs the viewer holds), or None for all of them."""
        if self.access is None or self.access.user.org_admin or self.teams is None:
            return None
        return [project for project in self.teams if self.sees(project)]


def viewer_of(people: "People | None", project_teams: Mapping[str, str] | None, user: User | None) -> Viewer:
    """What ``user`` sees. With no user, or sign-in off (``people`` is None): everything. Raises UserStoreError."""
    if people is None or user is None:
        return Viewer(teams=project_teams)  # nothing is hidden: the teams are only shown
    return Viewer(people.access(user), people.profile(user).accounts, project_teams)
