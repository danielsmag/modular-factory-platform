"""mfactory.sdk.testing: what users run to test their own pipe and project files."""

from importlib.resources import files
from pathlib import Path

import pytest

from mfactory.sdk import PipeDefinitionError
from mfactory.sdk.testing import pipes_in, projects_in

PIPE_FILE = """
from _areas import AREAS
from mfactory.sdk import Pipe, agent

for area in AREAS:
    with Pipe(area):
        agent("build", context=f"Only {area}/.")
"""


def test_a_file_loads_with_its_helpers_which_are_forgotten_after(tmp_path: Path) -> None:
    for area in ("web", "docs"):  # two folders, each with its own _areas helper
        folder: Path = tmp_path / area / "pipes"
        folder.mkdir(parents=True)
        (folder / "_areas.py").write_text(f"AREAS = [{area!r}]\n")
        (folder / "areas.py").write_text(PIPE_FILE)
        assert pipes_in(folder / "areas.py") == {
            area: {"start": "build", "steps": {"build": {"type": "agent", "context": f"Only {area}/."}}}
        }

    starter = Path(str(files("mfactory_core").joinpath("home_starter/projects/_example.py")))
    assert projects_in(starter)["payments-api"]["owners"] == ["dana", "yossi"]

    broken: Path = tmp_path / "broken.py"
    broken.write_text("from mfactory.sdk import agent\nagent('build')\n")
    with pytest.raises(PipeDefinitionError, match="inside `with Pipe"):
        pipes_in(broken)
