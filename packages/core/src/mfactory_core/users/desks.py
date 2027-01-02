"""Managing job desks. Each call names who asks, and checks what they see and may change.

An organization's admin manages every desk. A team's admin manages the desks they made, and only within their reach:
the teams they administer, those teams' members, and the projects of those teams or of no team. A desk opens its
projects to everyone on it, so nobody may share through one what is not theirs. So each change is in the audit log.
"""

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Final

from mfactory_core.users.access import Access
from mfactory_core.users.audit import AuditLog, AuditVia, changes
from mfactory_core.users.model import Desk, Team, User
from mfactory_core.users.people import NotAllowedError, PeopleError, TakenError, UnknownError
from mfactory_core.users.store import UserStore

MAX_DESK_NAME: Final = 100


@dataclass(frozen=True, slots=True)
class DeskContent:
    """What a desk is made of, as its manager asks for it."""

    name: str
    projects: tuple[str, ...] = ()
    teams: tuple[str, ...] = ()
    users: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class DeskSeen:
    desk: Desk
    manage: bool
    """Whether who asks may change and remove it."""


@dataclass(frozen=True, slots=True)
class DeskChoices:
    """What a manager may put on a desk. All empty for someone who manages none."""

    projects: tuple[str, ...] = ()
    teams: tuple[Team, ...] = ()
    people: tuple[User, ...] = ()


class Desks:
    def __init__(
        self, store: UserStore, project_teams: Callable[[], Mapping[str, str]], audit: AuditLog | None = None
    ) -> None:
        """``project_teams`` is each project the platform has now, and its team ("" for none). ``audit`` is left out by
        who only reads."""
        self._store = store
        self._audit = audit or AuditLog()
        self._project_teams = project_teams

    def seen_by(self, by: User) -> list[DeskSeen]:
        """The desks the user is on or manages: every desk for the organization's admin."""
        access: Access = self._access(by)
        return [
            DeskSeen(desk, _manages(access, desk))
            for desk in self._store.desks()
            if access.user.org_admin or _on(access, desk) or _manages(access, desk)
        ]

    def get(self, by: User, desk_id: int) -> DeskSeen:
        """A desk the user sees. Raises UnknownError for one they do not, as for one that is not there."""
        found: DeskSeen | None = next((seen for seen in self.seen_by(by) if seen.desk.id == desk_id), None)
        if found is None:
            raise UnknownError(f"there is no desk {desk_id}")
        return found

    def creates(self, by: User) -> bool:
        return self._access(by).manages_a_team

    def choices(self, by: User) -> DeskChoices:
        access: Access = self._access(by)
        if not access.manages_a_team:
            return DeskChoices()
        projects: Mapping[str, str] = self._project_teams()
        teams: tuple[Team, ...] = tuple(t for t in self._store.teams() if access.manages_team(t.slug))
        return DeskChoices(
            tuple(sorted(name for name, team in projects.items() if _within(access, team))),
            teams,
            tuple(u for u in self._reachable_users(access) if u.active),
        )

    def create(self, by: User, content: DeskContent, via: AuditVia = "page") -> Desk:
        access: Access = self._access(by)
        if not access.manages_a_team:
            raise NotAllowedError("only an admin of a team or of the organization may make a desk")
        made: Desk | None = self._store.create_desk(self._checked(access, content, Desk(0, "", by.id)))
        if made is None:
            raise TakenError(f'there is already a desk "{content.name.strip()}"')
        self._audit.record(by, "desk.add", made.name, _opens(made), via)
        return made

    def update(self, by: User, desk_id: int, content: DeskContent) -> Desk:
        desk: Desk = self._managed(by, desk_id)
        changed: Desk = self._checked(self._access(by), content, desk)
        if not self._store.update_desk(changed):
            raise TakenError(f'there is already a desk "{changed.name}"')
        if found := changes({"name": desk.name} | _opens(desk), {"name": changed.name} | _opens(changed)):
            self._audit.record(by, "desk.change", desk.name, found)
        return changed

    def remove(self, by: User, desk_id: int) -> None:
        desk: Desk = self._managed(by, desk_id)
        self._store.delete_desk(desk.id)
        self._audit.record(by, "desk.remove", desk.name, _opens(desk))

    def _access(self, user: User) -> Access:
        return Access(user, self._store.memberships(user.id))

    def _managed(self, by: User, desk_id: int) -> Desk:
        seen: DeskSeen = self.get(by, desk_id)
        if not seen.manage:
            raise NotAllowedError("only who made the desk, or an admin of the organization, may change it")
        return seen.desk

    def _reachable_users(self, access: Access) -> list[User]:
        if access.user.org_admin:
            return self._store.users()
        found: dict[int, User] = {
            member.user.id: member.user
            for team in self._store.teams()
            if access.manages_team(team.slug)
            for member in self._store.members(team.id)
        }
        return sorted(found.values(), key=lambda user: user.username)

    def _checked(self, access: Access, content: DeskContent, desk: Desk) -> Desk:
        """``desk`` with ``content``, when all of it is there and within the user's reach."""
        name: str = content.name.strip()
        if not 0 < len(name) <= MAX_DESK_NAME:
            raise PeopleError(f"a desk needs a name of 1 to {MAX_DESK_NAME} characters")
        projects: tuple[str, ...] = tuple(sorted(set(content.projects)))
        teams: tuple[str, ...] = tuple(sorted(set(content.teams)))
        users: tuple[str, ...] = tuple(sorted({u.strip().lower() for u in content.users}))

        known: Mapping[str, str] = self._project_teams()
        for project in projects:
            # A project the home no longer has may stay on a desk that had it, but is not added.
            if project not in known:
                if project not in desk.projects:
                    raise UnknownError(f'there is no project "{project}"')
            elif not _within(access, known[project]):
                raise NotAllowedError(f'the project "{project}" belongs to a team you do not administer')

        slugs: set[str] = {t.slug for t in self._store.teams()}
        for team in teams:
            if not access.manages_team(team):
                raise NotAllowedError(f'you do not administer the team "{team}"')
            if team not in slugs:
                raise UnknownError(f'there is no team "{team}"')

        reachable: set[str] = {u.username for u in self._reachable_users(access)}
        for username in users:
            if username not in reachable:
                if access.user.org_admin:
                    raise UnknownError(f'there is no user "{username}"')
                raise NotAllowedError(f'"{username}" is in no team you administer')
        return Desk(desk.id, name, desk.made_by, projects, teams, users)


def _opens(desk: Desk) -> dict[str, list[str]]:
    """Which projects the desk opens, and to whom, for the audit log."""
    return {"projects": list(desk.projects), "teams": list(desk.teams), "users": list(desk.users)}


def _within(access: Access, team: str) -> bool:
    """Whether a project of ``team`` is in the user's reach."""
    return not team or access.manages_team(team)


def _manages(access: Access, desk: Desk) -> bool:
    return access.user.org_admin or (desk.made_by == access.user.id and access.manages_a_team)


def _on(access: Access, desk: Desk) -> bool:
    return access.user.username in desk.users or any(team in access.teams for team in desk.teams)
