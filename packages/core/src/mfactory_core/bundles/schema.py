"""The bundle schema, and the check a ``bundle.yaml`` goes through."""

import json
from functools import cache
from importlib.resources import files
from pathlib import Path
from typing import Any

from mfactory_core import jsonschema_lite
from mfactory_core.bundles.model import Bundle


@cache
def bundle_schema() -> dict[str, Any]:
    """``bundle.schema.json``, read once. Its project is the one ``projects.schema.json`` defines."""
    schema: dict[str, Any] = json.loads(
        files("mfactory_core.bundles").joinpath("schema/bundle.schema.json").read_text()
    )
    # The file points at its sibling for editors; the validator reads local references only.
    sibling: str = files("mfactory_core").joinpath("projects/schema/projects.schema.json").read_text()
    siblings: dict[str, Any] = json.loads(sibling)["$defs"]
    # The project points at `handle` (its owners), so that definition must come along.
    schema["$defs"]["project"] = siblings["project"]
    schema["$defs"]["handle"] = siblings["handle"]
    return schema


def check(
    document: object, name: str, label: str, home: Path, pipes_folder: Path
) -> tuple[Bundle | None, tuple[str, ...]]:
    """The bundle a parsed ``bundle.yaml`` declares, or the reasons it does not match the schema."""
    if document is None:
        return None, (f"{label}: the file is empty. It must declare `projects:`",)
    errors: tuple[str, ...] = tuple(
        f"{label}: {where or '(top)'} {message}"
        for where, message in jsonschema_lite.validate(document, bundle_schema())
    )
    if errors or not isinstance(document, dict):
        return None, errors or (f"{label}: must be a mapping with `projects:`",)
    return (
        Bundle(
            name=name,
            file=label,
            home=home,
            pipes_folder=pipes_folder,
            description=document.get("description", ""),
            connections=dict(document.get("connections", {})),
            default_pipe=document.get("default_pipe"),
            projects=dict(document["projects"]),
        ),
        (),
    )
