"""The skeleton packages: each imports, is named after its folder, and the CLI answers --version."""

import importlib
from importlib.metadata import version

import pytest

from mfactory_cli.__main__ import main

SKELETONS: tuple[str, ...] = ("cli", "mcp", "executors", "store", "worker", "evals")


@pytest.mark.parametrize("name", SKELETONS)
def test_the_package_imports(name: str) -> None:
    assert importlib.import_module(f"mfactory_{name}").__doc__


@pytest.mark.parametrize("name", SKELETONS)
def test_the_distribution_is_named_after_its_folder(name: str) -> None:
    assert version(f"mfactory-{name}")


def test_the_cli_prints_its_version(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as exit_info:
        main(["--version"])
    assert exit_info.value.code == 0
    assert capsys.readouterr().out.startswith("mfactory ")


def test_the_cli_runs_with_no_arguments() -> None:
    assert main([]) == 0
