"""A bundle: projects that run together with the pipes and connections they share.

A bundle is one folder of the home repository, ``bundles/<name>/``. Its ``bundle.yaml`` names the projects
it binds, the connections they use and the pipe a job runs when none is named.
"""

from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from mfactory_core.errors import FactoryError


class BundleError(FactoryError):
    """A bundle cannot be loaded or used."""


@dataclass(frozen=True, slots=True)
class Bundle:
    name: str
    """The folder's name."""
    file: str
    """``bundle.yaml``, relative to the home repository."""
    home: Path
    """The home repository."""
    pipes_folder: Path
    """Where the bundle's own pipes go. It may not exist."""
    description: str = ""
    connections: Mapping[str, str] = field(default_factory=dict)
    """Role to connection id. Ids only: secrets stay in the connection stores."""
    default_pipe: str | None = None
    projects: Mapping[str, Mapping[str, Any]] = field(default_factory=dict)
    """The projects it declares, as written, with the fields of a ``projects/`` file."""


@dataclass(frozen=True, slots=True)
class BundleSet:
    bundles: Mapping[str, Bundle] = field(default_factory=dict)
    problems: tuple[str, ...] = ()
