"""The skeleton packages: each imports and is named after its folder."""

import importlib
from importlib.metadata import version

import pytest

SKELETONS: tuple[str, ...] = ("mcp", "executors", "store", "worker", "evals")


@pytest.mark.parametrize("name", SKELETONS)
def test_the_package_imports(name: str) -> None:
    assert importlib.import_module(f"mfactory_{name}").__doc__


@pytest.mark.parametrize("name", SKELETONS)
def test_the_distribution_is_named_after_its_folder(name: str) -> None:
    assert version(f"mfactory-{name}")
