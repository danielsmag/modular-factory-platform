"""The project's settings: ``factory/factory.toml``, layered over the defaults.

Each layer overrides the one before, setting by setting:

1. the defaults, declared below on ``FactorySettings``
2. ``factory/factory.toml``: the project's settings, committed
3. ``factory/factory.local.toml``: one person's overrides, not committed
4. environment variables ``MFACTORY_<SECTION>_<KEY>``, such as ``MFACTORY_PIPES_FOLDER``

A setting is a field of a section dataclass; its default and help text live there, so the starter
``factory.toml``, ``mfactory settings`` and the checks all come from one place. An unknown key or
a value of the wrong type is an error that names the file, never silently ignored.
"""

import json
import re
import tomllib
from collections.abc import Mapping
from dataclasses import dataclass, field, fields, replace
from functools import cache
from pathlib import Path
from typing import Any, get_type_hints

from mfactory_core.errors import FactoryError

SETTINGS_FILE = "factory/factory.toml"
LOCAL_SETTINGS_FILE = "factory/factory.local.toml"
SCHEMA = 1  # the version of the settings file's format
ENV_PREFIX = "MFACTORY_"
DEFAULT_SOURCE = "default"

type Scalar = str | int | float | bool


class SettingsError(FactoryError):
    """A settings file, an environment variable or a value given to ``settings set`` is not valid."""


def _setting(default: Scalar, help: str) -> Any:
    return field(default=default, metadata={"help": help})


@dataclass(frozen=True, slots=True)
class PipesSettings:
    folder: str = _setting("factory/pipes", "Where pipe files are (YAML or Python), from the repository root.")
    default: str = _setting("default", "The pipe a job runs when none is named.")
    load_timeout_seconds: float = _setting(10.0, "Time limit for loading one Python pipe file.")


@dataclass(frozen=True, slots=True)
class FactorySettings:
    """Every setting, by section. A new section is a new field here."""

    pipes: PipesSettings = field(default_factory=PipesSettings)


@dataclass(frozen=True, slots=True)
class SettingSpec:
    section: str
    key: str
    kind: type[Scalar]
    default: Scalar
    help: str

    @property
    def name(self) -> str:
        return f"{self.section}.{self.key}"

    @property
    def env(self) -> str:
        return f"{ENV_PREFIX}{self.section}_{self.key}".upper()

    def check(self, value: object, where: str) -> Scalar:
        """``value`` as this setting's type. An int is a fine float; a bool is not a number."""
        if self.kind is float and isinstance(value, int) and not isinstance(value, bool):
            return float(value)
        if isinstance(value, self.kind) and not (self.kind is not bool and isinstance(value, bool)):
            return value
        raise SettingsError(f"{where}: {self.name} must be {_KIND_WORDS[self.kind]} (got {json.dumps(value)})")

    def parse(self, text: str, where: str) -> Scalar:
        """A value typed as text, in an environment variable or on the command line."""
        try:
            if self.kind is bool:
                return {"true": True, "false": False, "1": True, "0": False}[text.strip().lower()]
            if self.kind is int:
                return int(text)
            if self.kind is float:
                return float(text)
        except KeyError, ValueError:
            prefix: str = f"{where}: " if where else ""
            raise SettingsError(f"{prefix}{self.name} must be {_KIND_WORDS[self.kind]} (got {text!r})") from None
        return text


_KIND_WORDS: dict[type, str] = {str: "text", int: "a whole number", float: "a number", bool: "true or false"}


@cache
def setting_specs() -> tuple[SettingSpec, ...]:
    """Every setting, in the order the sections and their fields are declared."""
    specs: list[SettingSpec] = []
    for section_field in fields(FactorySettings):
        section_type: type = get_type_hints(FactorySettings)[section_field.name]
        hints: dict[str, Any] = get_type_hints(section_type)
        for item in fields(section_type):
            specs.append(
                SettingSpec(section_field.name, item.name, hints[item.name], item.default, item.metadata["help"])
            )
    return tuple(specs)


def spec_for(name: str) -> SettingSpec:
    for spec in setting_specs():
        if spec.name == name:
            return spec
    known: str = ", ".join(spec.name for spec in setting_specs())
    raise SettingsError(f"{name} is not a setting. Settings: {known}")


@dataclass(frozen=True, slots=True)
class LoadedSettings:
    settings: FactorySettings
    sources: Mapping[str, str]
    """Where each setting's value comes from: ``default``, a file, or an environment variable."""

    def value(self, name: str) -> Scalar:
        spec: SettingSpec = spec_for(name)
        return getattr(getattr(self.settings, spec.section), spec.key)


def find_repo(start: Path) -> Path:
    """The project root: the nearest folder upward with ``factory/factory.toml``, else ``.git``, else ``start``."""
    start = start.resolve()
    for marker in (SETTINGS_FILE, ".git"):
        for folder in (start, *start.parents):
            if (folder / marker).exists():
                return folder
    return start


def read_values(document: Mapping[str, Any], label: str) -> dict[str, Scalar]:
    """The settings one file sets, by name, checked. Raises SettingsError naming the file and key."""
    by_section: dict[str, dict[str, SettingSpec]] = {}
    for spec in setting_specs():
        by_section.setdefault(spec.section, {})[spec.key] = spec
    values: dict[str, Scalar] = {}
    for section, table in document.items():
        if section == "schema":
            if table != SCHEMA:
                raise SettingsError(f"{label}: schema = {table!r}, but this version reads schema = {SCHEMA}")
            continue
        if section not in by_section:
            raise SettingsError(f"{label}: [{section}] is not a section. Sections: {', '.join(by_section)}")
        if not isinstance(table, dict):
            raise SettingsError(f"{label}: {section} must be a table, [{section}]")
        for key, value in table.items():
            spec: SettingSpec | None = by_section[section].get(key)
            if spec is None:
                raise SettingsError(
                    f"{label}: {section}.{key} is not a setting. In [{section}]: {', '.join(by_section[section])}"
                )
            values[spec.name] = spec.check(value, label)
    return values


def _read_file(path: Path, label: str) -> dict[str, Scalar]:
    if not path.is_file():
        return {}
    try:
        document: dict[str, Any] = tomllib.loads(path.read_text(encoding="utf-8"))
    except tomllib.TOMLDecodeError as e:
        raise SettingsError(f"{label}: {e}") from e
    return read_values(document, label)


def load_settings(repo: Path, env: Mapping[str, str]) -> LoadedSettings:
    """The settings in effect for the project at ``repo``, and where each value comes from."""
    values: dict[str, Scalar] = {}
    sources: dict[str, str] = {spec.name: DEFAULT_SOURCE for spec in setting_specs()}
    for label in (SETTINGS_FILE, LOCAL_SETTINGS_FILE):
        for name, value in _read_file(repo / label, label).items():
            values[name], sources[name] = value, label
    for spec in setting_specs():
        if spec.env in env:
            values[spec.name], sources[spec.name] = spec.parse(env[spec.env], spec.env), spec.env

    settings = FactorySettings()
    for name, value in values.items():
        spec = spec_for(name)
        section: object = getattr(settings, spec.section)
        settings = replace(settings, **{spec.section: replace(section, **{spec.key: value})})  # type: ignore[type-var]
    return LoadedSettings(settings, sources)


# ---- Writing ---------------------------------------------------------------


def toml_literal(value: Scalar) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int | float):
        return repr(value)
    return json.dumps(value, ensure_ascii=False)  # a JSON string is a valid TOML basic string


def render_settings_template() -> str:
    """The starter ``factory/factory.toml``: every setting with its help and default, commented out."""
    lines: list[str] = [
        "# modular-factory settings for this project. Commit this file.",
        "#",
        "# Every setting is listed with its default, commented out. Uncomment a line to change it.",
        f"# Personal overrides go in {LOCAL_SETTINGS_FILE}, which is not committed.",
        "# Environment variables win over both: MFACTORY_<SECTION>_<KEY>, such as MFACTORY_PIPES_FOLDER.",
        "#",
        "#   mfactory settings                  every setting, its value, and where the value comes from",
        "#   mfactory settings set KEY VALUE    change one here (--local: in factory.local.toml)",
        "",
        f"schema = {SCHEMA}",
    ]
    section: str | None = None
    for spec in setting_specs():
        if spec.section != section:
            section = spec.section
            lines += ["", f"[{section}]"]
        lines += [f"# {spec.help}", f"# {spec.key} = {toml_literal(spec.default)}"]
    return "\n".join(lines) + "\n"


LOCAL_SETTINGS_TEMPLATE = f"""\
# Your own overrides of {SETTINGS_FILE}, for this checkout only. Not committed.
# Same sections and keys as {SETTINGS_FILE}, for example:
#
#   [pipes]
#   load_timeout_seconds = 30
"""


def _set_line(text: str, section: str, key: str, literal: str) -> str:
    """``text`` with ``key = literal`` in ``[section]``: replacing the key, or its commented default, or added."""
    lines: list[str] = text.splitlines()
    header = re.compile(rf"^\s*\[\s*{re.escape(section)}\s*\]\s*(#.*)?$")
    start: int | None = next((i for i, line in enumerate(lines) if header.match(line)), None)
    if start is None:
        return text.rstrip("\n") + ("\n\n" if text.strip() else "") + f"[{section}]\n{key} = {literal}\n"
    end: int = next((i for i in range(start + 1, len(lines)) if re.match(r"^\s*\[", lines[i])), len(lines))
    active = re.compile(rf"^\s*{re.escape(key)}\s*=")
    commented = re.compile(rf"^\s*#\s*{re.escape(key)}\s*=")
    for pattern in (active, commented):
        for i in range(start + 1, end):
            if pattern.match(lines[i]):
                lines[i] = f"{key} = {literal}"
                return "\n".join(lines) + "\n"
    last: int = max((i for i in range(start, end) if lines[i].strip()), default=start)
    lines.insert(last + 1, f"{key} = {literal}")
    return "\n".join(lines) + "\n"


def set_setting(repo: Path, name: str, text: str, *, local: bool = False) -> Path:
    """Write one setting to ``factory.toml`` (or ``factory.local.toml``), keeping the rest of the file as it is.

    The value is checked first, and the whole file again after the change; a file that would not
    load is not written. Returns the file written.
    """
    spec: SettingSpec = spec_for(name)
    label: str = LOCAL_SETTINGS_FILE if local else SETTINGS_FILE
    value: Scalar = spec.parse(text, "")
    path: Path = repo / label
    before: str = path.read_text(encoding="utf-8") if path.is_file() else ""
    after: str = _set_line(before, spec.section, spec.key, toml_literal(value))
    try:
        read_values(tomllib.loads(after), label)
    except tomllib.TOMLDecodeError as e:
        raise SettingsError(f"{label}: the change would break the file ({e}); it was not written") from e
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(after, encoding="utf-8")
    return path
