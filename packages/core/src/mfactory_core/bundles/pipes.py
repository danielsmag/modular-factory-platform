"""A bundle's own pipes, read from its ``pipes/`` folder with the same rules as a repository's ``factory/pipes/``."""

from pathlib import Path

from mfactory_core.bundles.model import Bundle
from mfactory_core.pipes import PipeFile, PipeLoader, PipeSet, build_loader
from mfactory_core.python_files import DEFAULT_TIMEOUT_SECONDS


class BundlePipes:
    """Reads bundles' pipes. It keeps one loader per folder, so a Python pipe file runs again only when it changes.

    A file's name is its path from the home repository, such as ``bundles/acme/pipes/hotfix.yaml``.
    """

    def __init__(self, *, timeout: float = DEFAULT_TIMEOUT_SECONDS) -> None:
        self._timeout = timeout
        self._loaders: dict[Path, PipeLoader] = {}

    def files(self, bundle: Bundle) -> list[PipeFile]:
        """The files the bundle's projects inherit pipes from."""
        return self._loader(bundle.pipes_folder).read(bundle.pipes_folder, bundle.home)

    def load(self, bundle: Bundle) -> PipeSet:
        """The bundle's pipes alone, with every problem in them. This is where those problems are reported."""
        return self._loader(bundle.pipes_folder).load(bundle.pipes_folder, bundle.home)

    def _loader(self, folder: Path) -> PipeLoader:
        for gone in [known for known in self._loaders if not known.parent.exists()]:
            del self._loaders[gone]  # a bundle that was removed
        if folder not in self._loaders:
            self._loaders[folder] = build_loader(folder, timeout=self._timeout)
        return self._loaders[folder]
