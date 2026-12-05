"""The home repository: where a user manages the platform, as AIRFLOW_HOME is for Airflow.

It holds ``platform.toml`` (the platform's settings) and ``projects/`` (the GitHub repositories it
follows). Commands find it by ``MFACTORY_HOME``, else by the nearest folder upward with
``platform.toml``. ``mfactory home init`` writes a starter one.
"""

import tomllib
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field, fields, replace
from importlib.resources import files
from pathlib import Path
from typing import Any, Final

from mfactory_core.errors import FactoryError
from mfactory_core.project import InitResult, starter_tree, write_missing

HOME_FILE: Final = "platform.toml"
HOME_ENV: Final = "MFACTORY_HOME"
SCHEMA: Final = 1
_KINDS: Final[dict[type, str]] = {int: "a whole number", str: "a string", bool: "true or false"}
GITIGNORE_TEXT: Final = "# Repositories the platform downloads, and Python caches.\n.cache/\n__pycache__/\n"


class HomeError(FactoryError):
    """The home repository cannot be found, or its settings are wrong."""


@dataclass(frozen=True, slots=True)
class ServerSettings:
    host: str = "127.0.0.1"
    port: int = 4747


@dataclass(frozen=True, slots=True)
class GitHubSettings:
    api_url: str = "https://api.github.com"


@dataclass(frozen=True, slots=True)
class RefreshSettings:
    seconds: int = 60


@dataclass(frozen=True, slots=True)
class PlatformSettings:
    """``platform.toml``, by section. A new section is a new field here."""

    server: ServerSettings = field(default_factory=ServerSettings)
    github: GitHubSettings = field(default_factory=GitHubSettings)
    refresh: RefreshSettings = field(default_factory=RefreshSettings)


def find_home(start: Path, env: Mapping[str, str]) -> Path:
    """The home repository: ``MFACTORY_HOME``, else the nearest folder upward from ``start`` with ``platform.toml``."""
    named: str | None = env.get(HOME_ENV)
    if named:
        home: Path = Path(named).expanduser().resolve()
        if not (home / HOME_FILE).is_file():
            raise HomeError(
                f"{HOME_ENV}={named}, but {home / HOME_FILE} does not exist. Run `mfactory home init {home}`"
            )
        return home
    start = start.resolve()
    for folder in (start, *start.parents):
        if (folder / HOME_FILE).is_file():
            return folder
    raise HomeError(
        f"no home repository: no {HOME_FILE} in {start} or above, and {HOME_ENV} is not set. "
        "Run `mfactory home init` in the folder that should be one"
    )


def _section(cls: type[Any], table: object, name: str, label: str) -> Any:
    if not isinstance(table, dict):
        raise HomeError(f"{label}: {name} must be a table, [{name}]")
    defaults: Any = cls()
    known: dict[str, Any] = {f.name: getattr(defaults, f.name) for f in fields(cls)}
    values: dict[str, Any] = {}
    for key, value in table.items():
        if key not in known:
            raise HomeError(f"{label}: {name}.{key} is not a setting. In [{name}]: {', '.join(known)}")
        wanted: type = type(known[key])
        if type(value) is not wanted:
            raise HomeError(f"{label}: {name}.{key} must be {_KINDS.get(wanted, wanted.__name__)}, not {value!r}")
        values[key] = value
    return replace(defaults, **values)


def load_platform_settings(home: Path) -> PlatformSettings:
    """The settings in ``home``'s ``platform.toml``, over the defaults. Raises HomeError naming the key."""
    try:
        document: dict[str, Any] = tomllib.loads((home / HOME_FILE).read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise HomeError(f"{home / HOME_FILE} does not exist") from None
    except tomllib.TOMLDecodeError as e:
        raise HomeError(f"{HOME_FILE}: {e}") from e
    sections: dict[str, type[Any]] = {
        f.name: type(getattr(PlatformSettings(), f.name)) for f in fields(PlatformSettings)
    }
    settings: PlatformSettings = PlatformSettings()
    for name, table in document.items():
        if name == "schema":
            if table != SCHEMA:
                raise HomeError(f"{HOME_FILE}: schema = {table!r}, but this version reads schema = {SCHEMA}")
            continue
        if name not in sections:
            raise HomeError(f"{HOME_FILE}: [{name}] is not a section. Sections: {', '.join(sections)}")
        settings = replace(settings, **{name: _section(sections[name], table, name, HOME_FILE)})
    return settings


def home_starter_files() -> dict[str, Callable[[], str]]:
    """Every file ``home init`` writes, by path from the home repository."""
    written: dict[str, Callable[[], str]] = {".gitignore": lambda: GITIGNORE_TEXT}
    return written | starter_tree(files("mfactory_core").joinpath("home_starter"), "")


def init_home(home: Path) -> list[InitResult]:
    """Write the starter files that are missing under ``home``. Existing files are kept as they are."""
    return write_missing(home, home_starter_files())
