"""The people who use the platform. Passwords are not part of a user: the store keeps their hash apart."""

from dataclasses import dataclass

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
