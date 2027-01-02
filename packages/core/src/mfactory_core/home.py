"""The home repository: where a user manages the platform, as AIRFLOW_HOME is for Airflow.

It holds ``platform.toml`` (the platform's settings) and ``projects/`` (the GitHub repositories it
follows). The platform finds it by ``MFACTORY_HOME``, else by the nearest folder upward with
``platform.toml``. ``mfactory-init`` (the compose file's init service) writes a starter one.

An environment variable ``MFACTORY__<SECTION>__<KEY>`` wins over ``platform.toml``, as
``AIRFLOW__SECTION__KEY`` does over ``airflow.cfg``: ``MFACTORY__REFRESH__SECONDS=30``.
"""

import tomllib
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field, fields, replace
from decimal import Decimal
from importlib.resources import files
from importlib.resources.abc import Traversable
from pathlib import Path
from typing import Any, Final

from mfactory_core.errors import FactoryError
from mfactory_core.pricing import Price

HOME_FILE: Final = "platform.toml"
HOME_ENV: Final = "MFACTORY_HOME"
ENV_PREFIX: Final = "MFACTORY__"
SCHEMA: Final = 1
_KINDS: Final[dict[type, str]] = {
    int: "a whole number",
    str: "a string",
    bool: "true or false",
    tuple: "a list of strings",
    dict: "a table of strings",
}
GITIGNORE_TEXT: Final = (
    "# Repositories the platform downloads, Python caches, and the secrets docker-compose.yaml reads.\n"
    ".cache/\n__pycache__/\n.env\n"
)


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
class IssuesSettings:
    label: str = "factory"
    """An open issue with this label becomes a job. A project may name another label, or take no issues."""
    public_url: str = ""
    """The page's address, which the platform's comments on an issue link to. No link while it is empty."""
    authors: str = "anyone"
    """Whose issues and tickets become jobs: ``anyone``; ``users``, someone whose account is linked to a user; or
    ``team``, a member of the project's team. Another author's issue gets one comment. Needs ``[auth] login``."""


@dataclass(frozen=True, slots=True)
class JiraSettings:
    """Which Jira tickets become jobs, in any Jira project the ``jira_default`` connection sees. All is optional."""

    enabled: bool = True
    """False: no ticket becomes a job, for a connection that is there only for the Board."""
    label: str = ""
    """The label a ticket needs. Empty: ``[issues] label``."""
    sprint: str = ""
    """``open`` takes only tickets in an open sprint, not the backlog. Empty: both."""
    statuses: tuple[str, ...] = ()
    """Only tickets in one of these statuses. Empty: in any that is not done."""
    move: dict[str, str] = field(default_factory=dict)
    """``[jira.move]``: a step of the pipe, or ``done``, ``rejected`` or ``failed``, to the status its ticket gets."""


@dataclass(frozen=True, slots=True)
class SandboxSettings:
    url: str = "http://mfactory-sandbox:8790"
    """Where the worker reaches the sandbox service. Its bearer token is ``MFACTORY_SANDBOX_TOKEN`` in ``.env``."""
    command_timeout_seconds: int = 600
    """How long one command may run in a workspace before it is killed."""
    output_kb: int = 64
    """How much of a command's output is kept, from its end."""
    workspace_hours: int = 24
    """A workspace nobody has used for this long is removed by the sandbox's janitor."""


@dataclass(frozen=True, slots=True)
class TraceSettings:
    keep_days: int = 30
    """How long a run's events (what the agent said and did) are kept after the run ends. 0: for good. The run itself,
    with its tokens and cost, stays."""
    otlp_content: bool = False
    """Whether the optional OTLP export carries the text and the tool input and output (always redacted), and not
    only names, timings, tokens, cost and status."""


@dataclass(frozen=True, slots=True)
class PoliciesSettings:
    mode: str = "enforce"
    """``log``: the home's ``policies/`` refuse nothing, and a run's trace says what they would have (ADR 0027)."""


@dataclass(frozen=True, slots=True)
class PlannerSettings:
    enabled: bool = True
    """False: nobody can ask the planner, it looks for nothing, and the worker answers nothing for it."""
    scan_minutes: int = 30
    """How long after one comparison of the open jobs the next may start, when a job is new or has moved. 0: never."""
    max_tasks: int = 20
    """How many questions one user may have the planner answer on a schedule. 0: none, and nothing is asked so."""


@dataclass(frozen=True, slots=True)
class AuthSettings:
    login: bool = True
    """Whether the page and the API need a signed-in user. It takes the platform database: without one, nobody signs
    in and everything is open, as on a checkout run without compose."""
    session_days: int = 14
    """How long a sign-in lasts."""


@dataclass(frozen=True, slots=True)
class PlatformSettings:
    """``platform.toml``, by section. A new section is a new field here."""

    server: ServerSettings = field(default_factory=ServerSettings)
    auth: AuthSettings = field(default_factory=AuthSettings)
    github: GitHubSettings = field(default_factory=GitHubSettings)
    refresh: RefreshSettings = field(default_factory=RefreshSettings)
    connections: ConnectionsSettings = field(default_factory=ConnectionsSettings)
    issues: IssuesSettings = field(default_factory=IssuesSettings)
    jira: JiraSettings = field(default_factory=JiraSettings)
    sandbox: SandboxSettings = field(default_factory=SandboxSettings)
    trace: TraceSettings = field(default_factory=TraceSettings)
    policies: PoliciesSettings = field(default_factory=PoliciesSettings)
    planner: PlannerSettings = field(default_factory=PlannerSettings)
    prices: dict[str, Price] = field(default_factory=dict)
    """``[prices."provider:model"]``: what a model costs per million tokens, over the built-in prices."""


PRICE_KEYS: Final[tuple[str, ...]] = ("input", "output", "cache_read", "cache_write")


def _prices(table: object, label: str) -> dict[str, Price]:
    """``[prices."provider:model"]`` tables: ``input`` and ``output``, and perhaps the two cache prices."""
    if not isinstance(table, dict):
        raise HomeError(f"{label}: prices must be a table, [prices]")
    found: dict[str, Price] = {}
    for model, values in table.items():
        where = f'{label}: prices."{model}"'
        if not isinstance(values, dict):
            raise HomeError(f'{where} must be a table, [prices."{model}"]')
        for key in values:
            if key not in PRICE_KEYS:
                raise HomeError(f"{where}.{key} is not a setting. In the table: {', '.join(PRICE_KEYS)}")
        for key in ("input", "output"):
            if key not in values:
                raise HomeError(f"{where} needs {key}, dollars per million tokens")
        numbers: dict[str, Decimal] = {}
        for key, value in values.items():
            if isinstance(value, bool) or not isinstance(value, int | float) or value < 0:
                raise HomeError(f"{where}.{key} must be a number of dollars, not {value!r}")
            numbers[key] = Decimal(str(value))
        found[model] = Price(**numbers)
    return found


def find_home(start: Path, env: Mapping[str, str]) -> Path:
    """The home repository: ``MFACTORY_HOME``, else the nearest folder upward from ``start`` with ``platform.toml``."""
    named: str | None = env.get(HOME_ENV)
    if named:
        home: Path = Path(named).expanduser().resolve()
        if not (home / HOME_FILE).is_file():
            raise HomeError(
                f"{HOME_ENV}={named}, but {home / HOME_FILE} does not exist. Run `docker compose up` to make one"
            )
        return home
    start = start.resolve()
    for folder in (start, *start.parents):
        if (folder / HOME_FILE).is_file():
            return folder
    raise HomeError(
        f"no home repository: no {HOME_FILE} in {start} or above, and {HOME_ENV} is not set. "
        "Run `docker compose up` in the folder that should be one"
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
        elif type(value) is not wanted or (wanted is dict and not all(isinstance(v, str) for v in value.values())):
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
        if wanted is dict:
            raise HomeError(f"{variable}: a table is set in {HOME_FILE}, not in a variable")
    except (KeyError, ValueError):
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
    prices: dict[str, Price] = _prices(document.pop("prices"), HOME_FILE) if "prices" in document else {}
    sections: dict[str, type[Any]] = {  # `prices` is not one: its tables are named by model
        f.name: type(getattr(PlatformSettings(), f.name)) for f in fields(PlatformSettings) if f.name != "prices"
    }
    for name in document:
        if name not in sections:
            raise HomeError(f"{HOME_FILE}: [{name}] is not a section. Sections: {', '.join(sections)}")
    settings: PlatformSettings = PlatformSettings(prices=prices)
    for name, table in document.items():
        settings = replace(settings, **{name: _section(sections[name], table, name, HOME_FILE)})
    for name, values in _env_overrides(env, sections).items():
        settings = replace(settings, **{name: replace(getattr(settings, name), **values)})
    if settings.issues.authors not in ("anyone", "users", "team"):
        raise HomeError(f'issues.authors must be "anyone", "users" or "team", not {settings.issues.authors!r}')
    if settings.policies.mode not in ("enforce", "log"):
        raise HomeError(f'policies.mode must be "enforce" or "log", not {settings.policies.mode!r}')
    if settings.planner.scan_minutes < 0:
        raise HomeError(f"planner.scan_minutes must be 0 or more, not {settings.planner.scan_minutes}")
    if settings.planner.max_tasks < 0:
        raise HomeError(f"planner.max_tasks must be 0 or more, not {settings.planner.max_tasks}")
    if settings.jira.sprint not in ("", "open"):
        raise HomeError(f'jira.sprint must be "open" or left out, not {settings.jira.sprint!r}')
    return settings


@dataclass(frozen=True, slots=True)
class InitResult:
    path: str
    """Relative to the home."""
    created: bool
    """False when the file was there already and was kept as it was."""


def starter_tree(folder: Traversable, prefix: str) -> dict[str, Callable[[], str]]:
    """Every file under ``folder``, by its path from ``prefix``, with a function that gives its text."""
    found: dict[str, Callable[[], str]] = {}
    for item in folder.iterdir():
        if item.name == "__pycache__":
            continue
        path: str = f"{prefix}/{item.name}" if prefix else item.name
        if item.is_dir():
            found |= starter_tree(item, path)
        else:
            found[path] = item.read_text
    return found


def write_missing(root: Path, written: Mapping[str, Callable[[], str]]) -> list[InitResult]:
    """Write each file that is missing under ``root``, in path order. Existing files are kept as they are."""
    results: list[InitResult] = []
    for relative, text in sorted(written.items()):
        target: Path = root / relative
        if target.exists():
            results.append(InitResult(relative, created=False))
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text(), encoding="utf-8")
        results.append(InitResult(relative, created=True))
    return results


def home_starter_files() -> dict[str, Callable[[], str]]:
    """Every file ``mfactory-init`` writes, by path from the home repository."""
    written: dict[str, Callable[[], str]] = {".gitignore": lambda: GITIGNORE_TEXT}
    return written | starter_tree(files("mfactory_core").joinpath("home_starter"), "")


def init_home(home: Path) -> list[InitResult]:
    """Write the starter files that are missing under ``home``. Existing files are kept as they are.

    The one change to an existing file: ``.gitignore`` gets ``.env`` if it lacks it, so the secrets
    written next to it are never committed.

    ``policies/`` is written only when the home has none: a file a person removed from it, such as the one that permits
    everything, must not come back.
    """
    written: dict[str, Callable[[], str]] = home_starter_files()
    if (home / "policies").exists():
        written = {path: text for path, text in written.items() if not path.startswith("policies/")}
    results: list[InitResult] = write_missing(home, written)
    ignore: Path = home / ".gitignore"
    lines: list[str] = ignore.read_text(encoding="utf-8").splitlines()
    if ".env" not in (line.strip() for line in lines):
        ignore.write_text("\n".join([*lines, ".env"]) + "\n", encoding="utf-8")
    return results
