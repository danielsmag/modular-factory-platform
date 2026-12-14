"""``mfactory-init``: get a home ready before the platform starts, as ``airflow-init`` does.

The compose file runs it once per ``docker compose up``, and the API starts only after it exits 0.
It writes the starter files missing from the home, adds the sandbox's token to ``.env`` when that file has none, and
brings the platform database to the latest schema. Each step changes nothing when there is nothing to do, so it is safe
to run every time.
"""

import os
import secrets
import sys
from collections.abc import Mapping
from pathlib import Path
from typing import Final

from mfactory_core.db import DatabaseSchema
from mfactory_core.errors import FactoryError
from mfactory_core.home import HOME_ENV, init_home

DATABASE_ENV: Final = "MFACTORY_DATABASE_URL"
SANDBOX_TOKEN_ENV: Final = "MFACTORY_SANDBOX_TOKEN"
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


def run(env: Mapping[str, str]) -> list[str]:
    """Do each step and return what was done, one line each. Raises FactoryError on a bad database."""
    home: Path = Path(env.get(HOME_ENV) or ".").expanduser().resolve()
    lines: list[str] = [f"home: {home}"]
    lines += [f"  {'created' if result.created else 'kept   '}  {result.path}" for result in init_home(home)]
    lines.append(ensure_sandbox_token(home))
    url: str | None = env.get(DATABASE_ENV)
    if url:
        DatabaseSchema(url).upgrade()
        lines.append("database: at the latest schema")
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
