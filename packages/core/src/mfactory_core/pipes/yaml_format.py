"""Pipe files in YAML: reading them safely, and printing any pipe as YAML."""

import re
from collections.abc import Mapping
from functools import cache
from pathlib import Path
from typing import Any

import yaml

from mfactory_core.pipes.model import PipeFile, Pipeline
from mfactory_core.pipes.schema import KEY, check


@cache
def _loader() -> type[yaml.SafeLoader]:
    """A safe loader with YAML 1.2 booleans, so `on:` stays a key and `no` stays a word.

    It also refuses a key given twice in one mapping, where YAML would let the last one win.
    """

    class Loader(yaml.SafeLoader):
        pass

    Loader.yaml_implicit_resolvers = {
        first: [(tag, regexp) for tag, regexp in resolvers if tag != "tag:yaml.org,2002:bool"]
        for first, resolvers in yaml.SafeLoader.yaml_implicit_resolvers.items()
    }
    Loader.add_implicit_resolver(
        "tag:yaml.org,2002:bool", re.compile(r"^(?:true|True|TRUE|false|False|FALSE)$"), list("tTfF")
    )

    def mapping(self: yaml.SafeLoader, node: yaml.MappingNode, deep: bool = False) -> dict[Any, Any]:
        seen: set[Any] = set()
        for key_node, _ in node.value:
            key: Any = self.construct_object(key_node, deep=deep)
            if key in seen:
                raise yaml.constructor.ConstructorError(
                    None, None, f"{key!r} is given twice in one mapping", key_node.start_mark
                )
            seen.add(key)
        return yaml.SafeLoader.construct_mapping(self, node, deep)

    Loader.construct_mapping = mapping  # type: ignore[method-assign,assignment]
    return Loader


class YamlParseError(ValueError):
    """The text is not valid YAML; the message says where."""


def parse(text: str, label: str) -> object:
    """The document in ``text``. Raises YamlParseError with the line and column of the problem."""
    try:
        return yaml.load(text, Loader=_loader())  # noqa: S506 - a SafeLoader subclass
    except yaml.YAMLError as e:
        mark: Any = getattr(e, "problem_mark", None)
        where: str = f" (line {mark.line + 1}, column {mark.column + 1})" if mark is not None else ""
        problem: str = getattr(e, "problem", None) or str(e).splitlines()[0]
        context: str = getattr(e, "context", None) or ""
        extra: str = f" {context}" if context and context not in problem else ""
        raise YamlParseError(f"{label}{where}: {problem}{extra}") from e


class YamlReader:
    """Reads one YAML pipe file."""

    def read(self, path: Path, label: str) -> PipeFile:
        try:
            document: object = parse(path.read_text(encoding="utf-8"), label)
        except YamlParseError as e:
            return PipeFile(label, "yaml", errors=(str(e),))
        return check(document, label, "yaml")


class _Dumper(yaml.SafeDumper):
    pass


def _represent_mapping(dumper: yaml.SafeDumper, value: Mapping[str, Any]) -> yaml.Node:
    flow: bool = set(value) <= {"to", "max"} and "to" in value  # an edge: { to: build, max: 3 }
    return dumper.represent_mapping("tag:yaml.org,2002:map", value.items(), flow_style=flow or None)


_Dumper.add_representer(dict, _represent_mapping)


def dump_yaml(pipelines: Mapping[str, Pipeline] | Pipeline) -> str:
    """YAML text for one pipe or several, with ``extends`` merged in. A Python pipe prints as YAML too."""
    chosen: Mapping[str, Pipeline] = {pipelines.name: pipelines} if isinstance(pipelines, Pipeline) else pipelines
    document: dict[str, Any] = {KEY: {name: pipe.to_declaration() for name, pipe in chosen.items()}}
    return yaml.dump(document, Dumper=_Dumper, sort_keys=False, allow_unicode=True, default_flow_style=False, width=100)
