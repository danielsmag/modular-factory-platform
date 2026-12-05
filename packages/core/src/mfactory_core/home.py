"""The home repository: where a user manages the platform, as AIRFLOW_HOME is for Airflow.

It holds ``platform.toml`` (the platform's settings) and ``projects/`` (the GitHub repositories it
follows). Commands find it by ``MFACTORY_HOME``, else by the nearest folder upward with
``platform.toml``. ``mfactory home init`` writes a starter one.

An environment variable ``MFACTORY__<SECTION>__<KEY>`` wins over ``platform.toml``, as
``AIRFLOW__SECTION__KEY`` does over ``airflow.cfg``: ``MFACTORY__SERVER__PORT=8080``.
"""

import base64
import secrets
import tomllib
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field, fields, replace
from importlib.metadata import PackageNotFoundError, version
from importlib.resources import files
from pathlib import Path
from typing import Any, Final

from mfactory_core.errors import FactoryError
from mfactory_core.project import InitResult, starter_tree, write_missing

HOME_FILE: Final = "platform.toml"
HOME_ENV: Final = "MFACTORY_HOME"
ENV_PREFIX: Final = "MFACTORY__"
SCHEMA: Final = 1
_KINDS: Final[dict[type, str]] = {
    int: "a whole number",
    str: "a string",
    bool: "true or false",
    tuple: "a list of strings",
}
GITIGNORE_TEXT: Final = (
    "# Repositories the platform downloads, Python caches, and the secrets docker-compose.yml reads.\n"
    ".cache/\n__pycache__/\n.env\n"
)
CORE_PACKAGE: Final = "mfactory-core"
UNRELEASED: Final = "0.0.0"
RELEASES: Final = "https://github.com/danielsmag/modular-factory-platform/releases/download"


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
class ConnectionsSettings:
    stores: tuple[str, ...] = ("env", "postgres")
    """Where connections are looked up, in order: the first store with the id wins."""
    default: str = "postgres"
    """Where a new connection is saved unless another store is chosen."""
    aws_region: str = ""
    aws_prefix: str = "mfactory/connections/"


@dataclass(frozen=True, slots=True)
class PlatformSettings:
    """``platform.toml``, by section. A new section is a new field here."""

    server: ServerSettings = field(default_factory=ServerSettings)
    github: GitHubSettings = field(default_factory=GitHubSettings)
    refresh: RefreshSettings = field(default_factory=RefreshSettings)
    connections: ConnectionsSettings = field(default_factory=ConnectionsSettings)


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


def _defaults(cls: type[Any]) -> dict[str, Any]:
    """Each setting of a section, by key, with its default."""
    defaults: Any = cls()
    return {f.name: getattr(defaults, f.name) for f in fields(cls)}


def _section(cls: type[Any], table: object, name: str, label: str) -> Any:
    if not isinstance(table, dict):
        raise HomeError(f"{label}: {name} must be a table, [{name}]")
    known: dict[str, Any] = _defaults(cls)
    values: dict[str, Any] = {}
    for key, value in table.items():
        if key not in known:
            raise HomeError(f"{label}: {name}.{key} is not a setting. In [{name}]: {', '.join(known)}")
        wanted: type = type(known[key])
        if wanted is tuple and isinstance(value, list) and all(isinstance(item, str) for item in value):
            value = tuple(value)  # a TOML array
        elif type(value) is not wanted:
            raise HomeError(f"{label}: {name}.{key} must be {_KINDS.get(wanted, wanted.__name__)}, not {value!r}")
        values[key] = value
    return replace(cls(), **values)


def _parse(text: str, wanted: type, variable: str) -> object:
    """An environment variable's text as the setting's type."""
    try:
        if wanted is bool:
            return {"true": True, "false": False, "1": True, "0": False}[text.strip().lower()]
        if wanted is int:
            return int(text)
        if wanted is tuple:  # comma-separated, as Airflow's list settings are
            return tuple(item.strip() for item in text.split(",") if item.strip())
    except KeyError, ValueError:
        raise HomeError(f"{variable} must be {_KINDS[wanted]}, not {text!r}") from None
    return text


def _env_overrides(env: Mapping[str, str], sections: Mapping[str, type[Any]]) -> dict[str, dict[str, object]]:
    """Every ``MFACTORY__<SECTION>__<KEY>`` variable, typed, by section. Raises HomeError naming the variable."""
    overrides: dict[str, dict[str, object]] = {}
    for variable, text in env.items():
        if not variable.startswith(ENV_PREFIX):
            continue
        name, _, key = variable.removeprefix(ENV_PREFIX).lower().partition("__")
        if name not in sections:
            raise HomeError(f"{variable}: [{name}] is not a section. Sections: {', '.join(sections)}")
        known: dict[str, Any] = _defaults(sections[name])
        if key not in known:
            raise HomeError(f"{variable}: {name}.{key} is not a setting. In [{name}]: {', '.join(known)}")
        overrides.setdefault(name, {})[key] = _parse(text, type(known[key]), variable)
    return overrides


def load_platform_settings(home: Path, env: Mapping[str, str]) -> PlatformSettings:
    """``home``'s ``platform.toml``, then ``MFACTORY__<SECTION>__<KEY>`` variables, over the defaults.

    Raises HomeError naming the key or the variable.
    """
    try:
        document: dict[str, Any] = tomllib.loads((home / HOME_FILE).read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise HomeError(f"{home / HOME_FILE} does not exist") from None
    except tomllib.TOMLDecodeError as e:
        raise HomeError(f"{HOME_FILE}: {e}") from e
    schema: object = document.pop("schema", SCHEMA)
    if schema != SCHEMA:
        raise HomeError(f"{HOME_FILE}: schema = {schema!r}, but this version reads schema = {SCHEMA}")
    sections: dict[str, type[Any]] = {
        f.name: type(getattr(PlatformSettings(), f.name)) for f in fields(PlatformSettings)
    }
    for name in document:
        if name not in sections:
            raise HomeError(f"{HOME_FILE}: [{name}] is not a section. Sections: {', '.join(sections)}")
    settings: PlatformSettings = PlatformSettings()
    for name, table in document.items():
        settings = replace(settings, **{name: _section(sections[name], table, name, HOME_FILE)})
    for name, values in _env_overrides(env, sections).items():
        settings = replace(settings, **{name: replace(getattr(settings, name), **values)})
    return settings


def platform_version() -> str:
    """The installed version; in a checkout, where packages say 0.0.0, the release in its VERSION file."""
    try:
        installed: str = version(CORE_PACKAGE)
    except PackageNotFoundError:
        installed = UNRELEASED
    checkout: Path = Path(__file__).resolve().parents[4] / "VERSION"  # mfactory_core/src/core/packages/root
    if installed == UNRELEASED and checkout.is_file():
        return checkout.read_text(encoding="utf-8").strip()
    return installed


def release_wheel(distribution: str) -> str:
    """One package's wheel on this version's GitHub release, where the release workflow attaches it."""
    number: str = platform_version()
    return f"{RELEASES}/v{number}/{distribution.replace('-', '_')}-{number}-py3-none-any.whl"


def compose_text() -> str:
    """``docker-compose.yml``: the platform for this home, pinned to this version."""
    template: str = files("mfactory_core").joinpath("home_templates/docker-compose.yml").read_text(encoding="utf-8")
    return template.replace("@VERSION@", platform_version())


def env_text() -> str:
    """``.env``: the secrets ``docker-compose.yml`` reads, made here so each home has its own."""
    fernet_key: str = base64.urlsafe_b64encode(secrets.token_bytes(32)).decode()
    return (
        "# Secrets for docker-compose.yml, made by `mfactory home init`. Git ignores this file: never commit it.\n"
        f"POSTGRES_PASSWORD={secrets.token_urlsafe(24)}\n"
        "# Encrypts saved connections. Losing it loses them; changing it makes them unreadable.\n"
        f"MFACTORY_FERNET_KEY={fernet_key}\n"
        "# Reads private repositories, and more than GitHub's 60 requests an hour without one.\n"
        "# MFACTORY_GITHUB_TOKEN=\n"
    )


def home_starter_files() -> dict[str, Callable[[], str]]:
    """Every file ``home init`` writes, by path from the home repository."""
    written: dict[str, Callable[[], str]] = {
        ".gitignore": lambda: GITIGNORE_TEXT,
        ".env": env_text,
        "docker-compose.yml": compose_text,
    }
    return written | starter_tree(files("mfactory_core").joinpath("home_starter"), "")


def init_home(home: Path) -> list[InitResult]:
    """Write the starter files that are missing under ``home``. Existing files are kept as they are.

    The one change to an existing file: ``.gitignore`` gets ``.env`` if it lacks it, so the secrets
    written next to it are never committed.
    """
    results: list[InitResult] = write_missing(home, home_starter_files())
    ignore: Path = home / ".gitignore"
    lines: list[str] = ignore.read_text(encoding="utf-8").splitlines()
    if ".env" not in (line.strip() for line in lines):
        ignore.write_text("\n".join([*lines, ".env"]) + "\n", encoding="utf-8")
    return results
