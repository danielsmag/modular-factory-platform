"""The pipe schema, and the check every pipe file goes through whatever its format."""

import json
from functools import cache
from importlib.resources import files
from typing import Any

from mfactory_core import jsonschema_lite
from mfactory_core.pipes.model import FileFormat, PipeFile

KEY = "pipes"  # the top-level key of a pipe file


@cache
def pipe_schema() -> dict[str, Any]:
    """``pipe.schema.json``, read once."""
    return json.loads(files("mfactory_core.pipes").joinpath("schema/pipe.schema.json").read_text())


def check(document: object, label: str, file_format: FileFormat) -> PipeFile:
    """The pipes a parsed file declares, or none and the reasons when it does not match the schema."""
    if document is None:
        return PipeFile(label, file_format, errors=(f"{label}: the file is empty. It must declare `{KEY}:`",))
    errors: tuple[str, ...] = tuple(
        f"{label}: {where or '(top)'} {message}" for where, message in jsonschema_lite.validate(document, pipe_schema())
    )
    if errors or not isinstance(document, dict):
        return PipeFile(label, file_format, errors=errors or (f"{label}: must be a mapping with `{KEY}:`",))
    return PipeFile(label, file_format, pipes=dict(document[KEY]))


def step_errors(step: object, where: str) -> list[str]:
    """Problems with one step once ``extends`` is merged, when its type is known."""
    schema: dict[str, Any] = pipe_schema()
    validator = jsonschema_lite.Validator(schema)
    return [
        f"{where}{'.' + path if path else ''} {message}"
        for path, message in validator.errors(step, schema["$defs"]["step"])
    ]
