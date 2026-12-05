"""Core's errors. Every error core raises on purpose is a FactoryError, so a caller can catch them all."""


class FactoryError(Exception):
    """Something the user can fix: a bad setting, a broken pipe, a missing file."""


class DatabaseError(FactoryError):
    """The platform database URL is wrong, or Alembic could not apply the schema."""
