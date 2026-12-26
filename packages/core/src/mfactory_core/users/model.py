"""The people who use the platform. Passwords are not part of a user: the store keeps their hash apart."""

from dataclasses import dataclass
from datetime import datetime

from mfactory_core.errors import FactoryError


class UserStoreError(FactoryError):
    """The users cannot be read or written."""


@dataclass(frozen=True, slots=True)
class User:
    id: int
    username: str
    """Lower case, and unique: what a person signs in with."""
    name: str
    org_admin: bool = False
    """An admin of the organization may do everything."""
    active: bool = True
    """False: the user cannot sign in."""


type Provider = str
"""Where else a person has an account: ``github``, ``jira`` or ``slack``."""
PROVIDERS: tuple[Provider, ...] = ("github", "jira", "slack")


@dataclass(frozen=True, slots=True)
class ApiToken:
    """A token a user made for a script or an MCP client. The secret itself is not kept."""

    id: int
    name: str
    created_at: datetime
    last_used_at: datetime | None = None


@dataclass(frozen=True, slots=True)
class Team:
    id: int
    slug: str
    """What a project names its team by."""
    name: str


@dataclass(frozen=True, slots=True)
class Member:
    user: User
    admin: bool = False
    """A team's admin adds and removes its members."""


@dataclass(frozen=True, slots=True)
class Desk:
    """A job desk: some projects, and who is on it. Being on a desk opens its projects as being in their team does."""

    id: int
    name: str
    made_by: int | None = None
    """The id of the user who made it. None once that user is removed."""
    projects: tuple[str, ...] = ()
    teams: tuple[str, ...] = ()
    """The slugs of the teams on the desk."""
    users: tuple[str, ...] = ()
    """The usernames of the people on the desk by name."""
