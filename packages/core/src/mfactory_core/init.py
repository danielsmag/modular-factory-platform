"""``mfactory-init``: get a home ready before the platform starts, as ``airflow-init`` does.

The compose file runs it once per ``docker compose up``, and the API starts only after it exits 0.
It writes the starter files missing from the home and brings the platform database to the latest
schema. Both steps change nothing when there is nothing to do, so it is safe to run every time.
"""

import os
import sys
from collections.abc import Mapping
from pathlib import Path
from typing import Final

from mfactory_core.db import DatabaseSchema
from mfactory_core.errors import FactoryError
from mfactory_core.home import HOME_ENV, init_home

DATABASE_ENV: Final = "MFACTORY_DATABASE_URL"


def run(env: Mapping[str, str]) -> list[str]:
    """Do both steps and return what was done, one line each. Raises FactoryError on a bad database."""
    home: Path = Path(env.get(HOME_ENV) or ".").expanduser().resolve()
    lines: list[str] = [f"home: {home}"]
    lines += [f"  {'created' if result.created else 'kept   '}  {result.path}" for result in init_home(home)]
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
