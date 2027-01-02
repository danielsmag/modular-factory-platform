"""Managing users, teams and tracker accounts. Each call names who asks, and checks that they may. What it changes is
written to the audit log, write by write, so that a call that fails half way is logged as far as it went."""

import re
import secrets
from collections.abc import Collection, Mapping
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from typing import Final

from mfactory_core.errors import FactoryError
from mfactory_core.users.access import Access
from mfactory_core.users.audit import AuditLog, changes
from mfactory_core.users.auth import token_digest
from mfactory_core.users.model import (
    PROVIDERS,
    ApiToken,
    Member,
    Provider,
    Team,
    User,
    team_holder,
)
from mfactory_core.users.passwords import hash_password, verify_password
from mfactory_core.users.store import UserStore

MIN_PASSWORD: Final = 8
MAX_TOKEN_NAME: Final = 100
MAX_TOKEN_DAYS: Final = 365
DEFAULT_TOKEN_DAYS: Final = 90
TOKEN_PREFIX: Final = "mfp_"
"""Starts every API token, so one that leaks can be recognised."""
_NAME: Final = re.compile(r"[a-z0-9][a-z0-9._-]{0,63}")
"""A username or a team's slug."""
_GITHUB_LOGIN: Final = re.compile(r"[a-z0-9][a-z0-9-]{0,38}(\[bot\])?")


class PeopleError(FactoryError):
    """What was asked for cannot be done."""


class NotAllowedError(PeopleError):
    """The user may not do this."""


class UnknownError(PeopleError):
    """There is no such user or team."""


class TakenError(PeopleError):
    """The name or the account is someone else's."""


@dataclass(frozen=True, slots=True)
class Profile:
    """A user with what they belong to."""

    user: User
    teams: Mapping[str, bool]
    accounts: Mapping[Provider, str]


@dataclass(frozen=True, slots=True)
class TeamMembers:
    team: Team
    members: list[Member]
    manage: bool
    """Whether who asks may add and remove members."""


@dataclass(frozen=True, slots=True)
class UserChange:
    """What an admin changes of a user. None, or an account left out, stays as it is."""

    name: str | None = None
    org_admin: bool | None = None
    active: bool | None = None
    password: str | None = None
    accounts: Mapping[Provider, str] | None = None


class People:
    def __init__(self, store: UserStore, audit: AuditLog | None = None) -> None:
        """``audit`` is left out by who only reads."""
        self._store = store
        self._audit = audit or AuditLog()

    def access(self, user: User) -> Access:
        return Access(user, self._store.memberships(user.id), self._store.desk_projects(user.id))

    def active(self, username: str) -> User | None:
        """The user with that username, or None when there is none or they were switched off."""
        return next((user for user in self._store.users() if user.username == username and user.active), None)

    def who_sees(self, team: str, project: str, holding: Collection[str] = ()) -> list[User]:
        """The active users a job of ``project``, of ``team``, may be assigned to: those who see it, and the members
        of the ``holding`` teams, which the job is with."""
        found: list[User] = []
        for user in self._store.users():
            if not user.active:
                continue
            access: Access = self.access(user)
            if access.sees(team, project) or any(slug in access.teams for slug in holding):
                found.append(user)
        return found

    def names(self) -> dict[str, str]:
        """The name of each who can hold a job: each user by username, and each team."""
        teams: dict[str, str] = {team_holder(team.slug): team.name for team in self._store.teams()}
        return {user.username: user.name for user in self._store.users()} | teams

    def all_teams(self) -> list[Team]:
        """Every team: a job may be assigned to, or wait for, any of them."""
        return self._store.teams()

    def profile(self, user: User) -> Profile:
        return Profile(user, self._store.memberships(user.id), self._store.accounts(user.id))

    def access_of_account(self, provider: Provider, account: str) -> Access | None:
        """What the user who linked this tracker account may do. None when no active user has it."""
        user: User | None = self._store.account_user(provider, _account(provider, account)) if account else None
        return None if user is None else self.access(user)

    def team_accounts(self, slug: str, provider: Provider) -> list[str]:
        """The ``provider`` accounts of the team's active members, for those who linked one. Empty for no team."""
        team: Team | None = next((t for t in self._store.teams() if t.slug == slug), None)
        if team is None:
            return []
        found: list[str | None] = [
            self._store.accounts(member.user.id).get(provider)
            for member in self._store.members(team.id)
            if member.user.active
        ]
        return [account for account in found if account]

    def team_names(self, slug: str) -> list[str]:
        """The names of the team's active members. Empty for no team."""
        team: Team | None = next((t for t in self._store.teams() if t.slug == slug), None)
        if team is None:
            return []
        return [member.user.name for member in self._store.members(team.id) if member.user.active]

    def team_slugs(self) -> set[str]:
        """Every team's id, for checking the ones projects name."""
        return {team.slug for team in self._store.teams()}

    def users(self, by: User) -> list[Profile]:
        self._admin(by)
        return [self.profile(user) for user in self._store.users()]

    def add_user(self, by: User, username: str, name: str, password: str, *, org_admin: bool = False) -> Profile:
        self._admin(by)
        username = _checked_name(username, "username")
        made: User | None = self._store.create(
            username, name.strip() or username, _hashed(password), org_admin=org_admin
        )
        if made is None:
            raise TakenError(f'there is already a user "{username}"')
        self._audit.record(by, "user.add", made.username, {"name": made.name, "org_admin": made.org_admin})
        return self.profile(made)

    def change_user(self, by: User, username: str, change: UserChange) -> Profile:
        self._admin(by)
        user: User = self._user(username)
        if user.id == by.id and (change.active is False or change.org_admin is False):
            raise PeopleError("you cannot disable yourself or give up your own admin role: ask another admin")
        password_hash: str | None = None if change.password is None else _hashed(change.password)
        changed: User = replace(
            user,
            name=user.name if change.name is None else change.name.strip() or user.username,
            org_admin=user.org_admin if change.org_admin is None else change.org_admin,
            active=user.active if change.active is None else change.active,
        )
        self._link(by, user, change.accounts or {})
        self._update(by, user, changed)
        if password_hash is not None:
            self._store.set_password(user.id, password_hash)
            self._audit.record(by, "user.password", user.username, {})
        if password_hash is not None or not changed.active:
            self._store.end_sessions(user.id)
        return self.profile(changed)

    def change_account(self, by: User, name: str | None, accounts: Mapping[Provider, str]) -> Profile:
        """A user's own name and linked accounts."""
        changed: User = replace(by, name=by.name if name is None else name.strip() or by.username)
        self._link(by, by, accounts)
        self._update(by, by, changed)
        return self.profile(changed)

    def change_password(self, by: User, current: str, new: str, session: str) -> None:
        """A user's own password. ``session`` is the token they ask with: every other sign-in of theirs ends."""
        found: tuple[User, str] | None = self._store.credentials(by.username)
        if found is None or not verify_password(current, found[1]):
            raise PeopleError("the current password is wrong")
        self._store.set_password(by.id, _hashed(new))
        self._audit.record(by, "user.password", by.username, {})
        self._store.end_sessions(by.id, keep=token_digest(session))

    def tokens(self, by: User) -> list[ApiToken]:
        """A user's own API tokens."""
        return self._store.tokens(by.id)

    def add_token(self, by: User, name: str, days: int = DEFAULT_TOKEN_DAYS) -> tuple[ApiToken, str]:
        """A new API token of the user's, which works for ``days``, and its secret, which is shown this once."""
        name = name.strip()
        if not 0 < len(name) <= MAX_TOKEN_NAME:
            raise PeopleError(f"a token needs a name of 1 to {MAX_TOKEN_NAME} characters")
        if not 0 < days <= MAX_TOKEN_DAYS:
            raise PeopleError(f"a token works for 1 to {MAX_TOKEN_DAYS} days")
        secret: str = TOKEN_PREFIX + secrets.token_urlsafe(32)
        ends: datetime = datetime.now(UTC) + timedelta(days=days)
        made: ApiToken = self._store.add_token(by.id, name, token_digest(secret), ends)
        self._audit.record(by, "token.add", by.username, {"token": made.name, "expires": ends.date().isoformat()})
        return made, secret

    def remove_token(self, by: User, token_id: int) -> None:
        token: ApiToken | None = next((t for t in self._store.tokens(by.id) if t.id == token_id), None)
        if token is None or not self._store.drop_token(by.id, token_id):
            raise UnknownError("you have no such token")
        self._audit.record(by, "token.remove", by.username, {"token": token.name})

    def teams(self, by: User) -> list[TeamMembers]:
        """The organization's teams for its admin, else the teams the user is in."""
        access: Access = self.access(by)
        return [
            TeamMembers(team, self._store.members(team.id), access.manages_team(team.slug))
            for team in self._store.teams()
            if access.in_team(team.slug)
        ]

    def directory(self, by: User) -> list[User]:
        """Who can be added to a team, for someone who manages one."""
        return [u for u in self._store.users() if u.active] if self.access(by).manages_a_team else []

    def add_team(self, by: User, slug: str, name: str) -> Team:
        self._admin(by)
        slug = _checked_name(slug, "team id")
        made: Team | None = self._store.create_team(slug, name.strip() or slug)
        if made is None:
            raise TakenError(f'there is already a team "{slug}"')
        self._audit.record(by, "team.add", made.slug, {"name": made.name})
        return made

    def describe_team(self, by: User, slug: str, does: str) -> None:
        team: Team = self._managed(by, slug)
        does = " ".join(does.split())
        self._store.describe_team(team.id, does)
        if changed := changes({"does": team.does}, {"does": does}):
            self._audit.record(by, "team.change", team.slug, changed)

    def remove_team(self, by: User, slug: str) -> None:
        self._admin(by)
        team: Team = self._team(slug)
        members: list[str] = [member.user.username for member in self._store.members(team.id)]
        self._store.delete_team(team.id)
        self._audit.record(by, "team.remove", team.slug, {"name": team.name, "members": members})

    def set_member(self, by: User, slug: str, username: str, *, admin: bool) -> None:
        team: Team = self._managed(by, slug)
        user: User = self._user(username)
        was: bool | None = self._store.memberships(user.id).get(team.slug)
        self._store.set_member(team.id, user.id, admin=admin)
        if was is None:
            self._audit.record(by, "team.member.add", f"{team.slug}/{user.username}", {"admin": admin})
        elif changed := changes({"admin": was}, {"admin": admin}):
            self._audit.record(by, "team.member.change", f"{team.slug}/{user.username}", changed)

    def remove_member(self, by: User, slug: str, username: str) -> None:
        team: Team = self._managed(by, slug)
        user: User = self._user(username)
        was: bool | None = self._store.memberships(user.id).get(team.slug)
        self._store.remove_member(team.id, user.id)
        if was is not None:
            self._audit.record(by, "team.member.remove", f"{team.slug}/{user.username}", {"admin": was})

    def _admin(self, by: User) -> None:
        if not self.access(by).manages_people:
            raise NotAllowedError("only an admin of the organization may do this")

    def _managed(self, by: User, slug: str) -> Team:
        # Refused before the team is looked up, so the answer does not say which teams there are.
        if not self.access(by).manages_team(slug):
            raise NotAllowedError(f'only an admin of the team "{slug}" or of the organization may do this')
        return self._team(slug)

    def _team(self, slug: str) -> Team:
        found: Team | None = next((t for t in self._store.teams() if t.slug == slug), None)
        if found is None:
            raise UnknownError(f'there is no team "{slug}"')
        return found

    def _user(self, username: str) -> User:
        found: tuple[User, str] | None = self._store.credentials(username.strip().lower())
        if found is None:
            raise UnknownError(f'there is no user "{username}"')
        return found[0]

    def _update(self, by: User, user: User, to: User) -> None:
        self._store.update_user(to)
        was, now = (
            {"name": each.name, "org_admin": each.org_admin, "active": each.active} for each in (user, to)
        )
        if changed := changes(was, now):
            self._audit.record(by, "user.change", user.username, changed)

    def _link(self, by: User, user: User, accounts: Mapping[Provider, str]) -> None:
        # All are checked before the first is written.
        wanted: dict[Provider, str] = {provider: _account(provider, text) for provider, text in accounts.items()}
        had: dict[Provider, str] = self._store.accounts(user.id) if wanted else {}
        for provider, account in wanted.items():
            if not self._store.set_account(user.id, provider, account):
                raise TakenError(f"the {provider} account {account} is linked to another user")
            if changed := changes({provider: had.get(provider, "")}, {provider: account}):
                self._audit.record(by, "account.change", user.username, changed)


def _checked_name(text: str, what: str) -> str:
    name: str = text.strip().lower()
    if not _NAME.fullmatch(name):
        raise PeopleError(f"a {what} is 1 to 64 letters, digits, dots, dashes or underscores")
    return name


def _hashed(password: str) -> str:
    if len(password) < MIN_PASSWORD:
        raise PeopleError(f"a password needs at least {MIN_PASSWORD} characters")
    return hash_password(password)


def _account(provider: Provider, text: str) -> str:
    """The account as the tracker names the person."""
    if provider not in PROVIDERS:
        raise PeopleError(f'"{provider}" is not a provider: {", ".join(PROVIDERS)}')
    account: str = text.strip()
    if provider == "github":
        account = account.removeprefix("@").lower()  # GitHub's logins ignore case
        if account and not _GITHUB_LOGIN.fullmatch(account):
            raise PeopleError(f'"{text}" is not a GitHub username')
    if len(account) > 200:
        raise PeopleError(f"the {provider} account is too long")
    return account
