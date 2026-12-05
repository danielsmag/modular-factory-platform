"""Alembic runtime. ``MFACTORY_DATABASE_URL`` overrides the URL in ``alembic.ini``."""

import os
from logging.config import fileConfig

from alembic import context
from alembic.config import Config
from sqlalchemy import engine_from_config, pool
from sqlalchemy.engine import Engine

from mfactory_core.db.schema import sqlalchemy_url

config: Config = context.config
if config.config_file_name is not None:
    fileConfig(config.config_file_name)

database_url: str | None = os.environ.get("MFACTORY_DATABASE_URL")
if database_url:
    config.set_main_option("sqlalchemy.url", sqlalchemy_url(database_url).replace("%", "%%"))


def run_migrations_offline() -> None:
    url: str | None = config.get_main_option("sqlalchemy.url")
    context.configure(url=url, literal_binds=True, dialect_opts={"paramstyle": "named"})
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    section: dict[str, str] = config.get_section(config.config_ini_section, {})
    connectable: Engine = engine_from_config(section, prefix="sqlalchemy.", poolclass=pool.NullPool)
    with connectable.connect() as connection:
        context.configure(connection=connection, target_metadata=None)
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
