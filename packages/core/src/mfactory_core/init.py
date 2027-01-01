"""``mfactory-init``: get a home ready before the platform starts, as ``airflow-init`` does.

The compose file runs it once per ``docker compose up``, and the API starts only after it exits 0.
It writes the starter files missing from the home, and into a new one the skills for a coding tool. It adds the
sandbox's token to ``.env`` when that file has none, brings the platform database to the latest schema, and makes the
first user, ``admin``, when there is none. Each step changes nothing when there is nothing to do, so it is safe to run
every time.
"""

import os
import secrets
import sys
from collections.abc import Mapping
from pathlib import Path
from typing import Final

from mfactory_core.db import DatabaseSchema
from mfactory_core.errors import FactoryError
from mfactory_core.home import HOME_ENV, HOME_FILE, init_home
from mfactory_core.skill_kit import SkillError, SkillKit, Tool, shipped_skills, targets
from mfactory_core.users import UserStore, hash_password, user_store_state

DATABASE_ENV: Final = "MFACTORY_DATABASE_URL"
SANDBOX_TOKEN_ENV: Final = "MFACTORY_SANDBOX_TOKEN"
ADMIN_PASSWORD_ENV: Final = "MFACTORY_ADMIN_PASSWORD"
VERSION_ENV: Final = "MFACTORY_VERSION"
ADMIN: Final = "admin"
ENV_FILE: Final = ".env"


def ensure_sandbox_token(home: Path) -> str:
    """Give the home's ``.env`` a sandbox token if it has none. Says what it did, in one line.

    It never makes the file: a home that keeps its secrets elsewhere is told to set the token there. A token it
    wrote is read by the services at their next start, so ``docker compose up -d`` has to run again.
    """
    path: Path = home / ENV_FILE
    if not path.is_file():
        return (
            f"sandbox: no {ENV_FILE} in the home: set {SANDBOX_TOKEN_ENV} where you keep secrets "
            "(openssl rand -hex 32)"
        )
    lines: list[str] = path.read_text(encoding="utf-8").splitlines()
    named: list[str] = [line for line in lines if line.partition("=")[0].strip() == SANDBOX_TOKEN_ENV]
    if any(line.partition("=")[2].strip() for line in named):
        return f"sandbox: {SANDBOX_TOKEN_ENV} is set"
    kept: list[str] = [line for line in lines if line not in named]
    path.write_text("\n".join([*kept, f"{SANDBOX_TOKEN_ENV}={secrets.token_hex(32)}"]) + "\n", encoding="utf-8")
    return (
        f"sandbox: wrote {SANDBOX_TOKEN_ENV} to {ENV_FILE}. "
        "Run `docker compose up -d` again so the worker and the sandbox read it"
    )


def install_skills(home: Path, version: str) -> str:
    """Write the skills kit into a new home, for every coding tool. Says what it did, in one line.

    Only a new home gets it: this runs at each start, and must not bring back what the user deleted. A file in the way
    is no reason to keep the platform from starting.
    """
    kit = SkillKit(version, shipped_skills())
    folders: list[Path] = targets(home, list(Tool))
    try:
        for folder in folders:
            kit.install(folder)
    except SkillError as e:
        return f"skills: not installed: {e}"
    return f"skills: installed in {', '.join(str(folder.relative_to(home)) for folder in folders)}"


def _in_env_file(home: Path, name: str) -> str:
    """``name``'s value in the home's ``.env``, or ""."""
    path: Path = home / ENV_FILE
    lines: list[str] = path.read_text(encoding="utf-8").splitlines() if path.is_file() else []
    values: list[str] = [line.partition("=")[2].strip() for line in lines if line.partition("=")[0].strip() == name]
    return values[-1] if values else ""


def ensure_admin(home: Path, env: Mapping[str, str], users: UserStore) -> str:
    """Make ``admin``, an admin of the organization, when there is no user at all. Says what it did, in one line.

    Its password is ``MFACTORY_ADMIN_PASSWORD``; when that is not set, one is made and written to ``.env``. The
    password is never printed: the log of this service is kept.
    """
    if users.count():
        return "users: there are users"
    password: str = env.get(ADMIN_PASSWORD_ENV) or _in_env_file(home, ADMIN_PASSWORD_ENV)
    where: str = ADMIN_PASSWORD_ENV
    if not password:
        path: Path = home / ENV_FILE
        if not path.is_file():
            return f"users: none yet: set {ADMIN_PASSWORD_ENV} and run this again to make {ADMIN}"
        password = secrets.token_urlsafe(12)
        kept: list[str] = [
            line
            for line in path.read_text(encoding="utf-8").splitlines()
            if line.partition("=")[0].strip() != ADMIN_PASSWORD_ENV
        ]
        path.write_text("\n".join([*kept, f"{ADMIN_PASSWORD_ENV}={password}"]) + "\n", encoding="utf-8")
        where = f"{ADMIN_PASSWORD_ENV} in {ENV_FILE}"
    users.create(ADMIN, "Administrator", hash_password(password), org_admin=True)
    return f"users: made {ADMIN}; its password is {where}"


def run(env: Mapping[str, str]) -> list[str]:
    """Do each step and return what was done, one line each. Raises FactoryError on a bad database."""
    home: Path = Path(env.get(HOME_ENV) or ".").expanduser().resolve()
    lines: list[str] = [f"home: {home}"]
    written = init_home(home)
    lines += [f"  {'created' if result.created else 'kept   '}  {result.path}" for result in written]
    if any(result.created and result.path == HOME_FILE for result in written):
        lines.append(install_skills(home, env.get(VERSION_ENV) or "0.0.0"))
    lines.append(ensure_sandbox_token(home))
    url: str | None = env.get(DATABASE_ENV)
    if url:
        DatabaseSchema(url).upgrade()
        lines.append("database: at the latest schema")
        users: UserStore | None = user_store_state(env).store
        if users is not None:
            lines.append(ensure_admin(home, env, users))
    else:
        lines.append(f"database: {DATABASE_ENV} is not set, nothing to migrate")
    return lines


def main() -> int:
    try:
        lines: list[str] = run(os.environ)
    except FactoryError as e:
        print(f"Error: {e}", file=sys.stderr)
        return 1
    print("\n".join(lines))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
