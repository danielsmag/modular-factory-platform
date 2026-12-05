"""The subscription schema, and the check every subscription file goes through whatever its format."""

import json
from functools import cache
from importlib.resources import files
from typing import Any

from mfactory_core import jsonschema_lite
from mfactory_core.projects.model import FileFormat, ProjectFile

KEY = "projects"  # the top-level key of a subscription file


@cache
def projects_schema() -> dict[str, Any]:
    """``projects.schema.json``, read once."""
    return json.loads(files("mfactory_core.projects").joinpath("schema/projects.schema.json").read_text())


def check(document: object, label: str, file_format: FileFormat) -> ProjectFile:
    """The projects a parsed file declares, or none and the reasons when it does not match the schema."""
    if document is None:
        return ProjectFile(label, file_format, errors=(f"{label}: the file is empty. It must declare `{KEY}:`",))
    errors: tuple[str, ...] = tuple(
        f"{label}: {where or '(top)'} {message}"
        for where, message in jsonschema_lite.validate(document, projects_schema())
    )
    if errors or not isinstance(document, dict):
        return ProjectFile(label, file_format, errors=errors or (f"{label}: must be a mapping with `{KEY}:`",))
    return ProjectFile(label, file_format, projects=dict(document[KEY]))
