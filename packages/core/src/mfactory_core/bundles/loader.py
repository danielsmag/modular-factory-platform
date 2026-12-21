"""Finding a home repository's bundles: one folder each in ``bundles/``, with a ``bundle.yaml`` inside.

A folder that starts with ``_`` or ``.`` is skipped, so a template can sit next to the bundles. A broken
bundle is reported and the others still load.
"""

import re
from pathlib import Path
from typing import Final

from mfactory_core.bundles.model import Bundle, BundleSet
from mfactory_core.bundles.schema import check
from mfactory_core.pipes.yaml_format import YamlParseError, parse

FOLDER: Final = "bundles"  # in the home repository
FILE: Final = "bundle.yaml"
PIPES: Final = "pipes"  # in the bundle's folder
NAME: Final = re.compile(r"^[a-z0-9][a-z0-9._-]*$")  # the pattern of a project name


def load_bundles(home: Path) -> BundleSet:
    """Every bundle of the home repository at ``home``."""
    root: Path = Path(home).resolve()
    folder: Path = root / FOLDER
    if not folder.is_dir():
        return BundleSet()
    found: dict[str, Bundle] = {}
    problems: list[str] = []
    for path in sorted(p for p in folder.iterdir() if p.is_dir() and not p.name.startswith(("_", "."))):
        label: str = f"{FOLDER}/{path.name}/{FILE}"
        if not NAME.fullmatch(path.name):
            problems.append(f"{FOLDER}/{path.name}: a bundle's name must be lowercase letters, digits, dots, _ and -")
            continue
        file: Path = path / FILE
        if not file.is_file():
            problems.append(f"{FOLDER}/{path.name}: has no {FILE}")
            continue
        try:
            document: object = parse(file.read_text(encoding="utf-8"), label)
        except YamlParseError as e:
            problems.append(str(e))
            continue
        bundle, errors = check(document, path.name, label, root, path / PIPES)
        problems.extend(errors)
        if bundle is not None:
            found[path.name] = bundle
    return BundleSet(bundles=found, problems=tuple(problems))
