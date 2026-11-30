"""factory/factory.toml: layers, checks, and `settings set` editing one line."""

import tomllib
from pathlib import Path

import pytest

from mfactory_core.config import (
    LOCAL_SETTINGS_FILE,
    SETTINGS_FILE,
    SettingsError,
    find_repo,
    load_settings,
    render_settings_template,
    set_setting,
    setting_specs,
)


def write(repo: Path, relative: str, text: str) -> None:
    path: Path = repo / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


def test_with_no_files_every_setting_is_its_default(tmp_path: Path) -> None:
    loaded = load_settings(tmp_path, {})
    assert loaded.settings.pipes.folder == "factory/pipes"
    assert loaded.settings.pipes.load_timeout_seconds == 10.0
    assert set(loaded.sources.values()) == {"default"}


def test_each_layer_overrides_the_one_before(tmp_path: Path) -> None:
    write(tmp_path, SETTINGS_FILE, '[pipes]\nfolder = "a"\ndefault = "hotfix"\nload_timeout_seconds = 5\n')
    write(tmp_path, LOCAL_SETTINGS_FILE, '[pipes]\nfolder = "b"\nload_timeout_seconds = 7\n')
    loaded = load_settings(tmp_path, {"MFACTORY_PIPES_LOAD_TIMEOUT_SECONDS": "9.5"})
    pipes = loaded.settings.pipes
    assert (pipes.folder, pipes.default, pipes.load_timeout_seconds) == ("b", "hotfix", 9.5)
    assert loaded.sources == {
        "pipes.folder": LOCAL_SETTINGS_FILE,
        "pipes.default": SETTINGS_FILE,
        "pipes.load_timeout_seconds": "MFACTORY_PIPES_LOAD_TIMEOUT_SECONDS",
    }


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("[pipe]\n", r"\[pipe\] is not a section"),
        ('[pipes]\ncolour = "red"\n', "pipes.colour is not a setting"),
        ("[pipes]\nload_timeout_seconds = true\n", "must be a number"),
        ("[pipes]\nfolder = 3\n", "must be text"),
        ("schema = 2\n", "reads schema = 1"),
        ("[pipes\n", "factory/factory.toml"),
    ],
)
def test_a_bad_settings_file_is_an_error_that_names_it(tmp_path: Path, text: str, message: str) -> None:
    write(tmp_path, SETTINGS_FILE, text)
    with pytest.raises(SettingsError, match=message):
        load_settings(tmp_path, {})


def test_a_bad_environment_value_names_the_variable(tmp_path: Path) -> None:
    with pytest.raises(SettingsError, match="MFACTORY_PIPES_LOAD_TIMEOUT_SECONDS"):
        load_settings(tmp_path, {"MFACTORY_PIPES_LOAD_TIMEOUT_SECONDS": "soon"})


def test_the_starter_file_lists_every_setting_and_changes_nothing(tmp_path: Path) -> None:
    text: str = render_settings_template()
    for spec in setting_specs():
        assert f"# {spec.key} = " in text
    write(tmp_path, SETTINGS_FILE, text)
    assert set(load_settings(tmp_path, {}).sources.values()) == {"default"}


def test_set_replaces_the_commented_default_and_keeps_the_rest(tmp_path: Path) -> None:
    write(tmp_path, SETTINGS_FILE, render_settings_template())
    set_setting(tmp_path, "pipes.default", "hotfix")
    set_setting(tmp_path, "pipes.default", "docs")
    text: str = (tmp_path / SETTINGS_FILE).read_text()
    assert 'default = "docs"' in text and "# default =" not in text and "hotfix" not in text
    assert "# folder = " in text and "# The pipe a job runs when none is named." in text
    assert load_settings(tmp_path, {}).settings.pipes.default == "docs"


def test_set_creates_the_file_or_the_section_when_missing(tmp_path: Path) -> None:
    set_setting(tmp_path, "pipes.load_timeout_seconds", "30", local=True)
    assert tomllib.loads((tmp_path / LOCAL_SETTINGS_FILE).read_text()) == {"pipes": {"load_timeout_seconds": 30.0}}


def test_set_refuses_an_unknown_setting_or_a_wrong_value_and_writes_nothing(tmp_path: Path) -> None:
    with pytest.raises(SettingsError, match="Settings: pipes.folder"):
        set_setting(tmp_path, "pipes.colour", "red")
    with pytest.raises(SettingsError, match="must be a number"):
        set_setting(tmp_path, "pipes.load_timeout_seconds", "soon")
    assert not (tmp_path / SETTINGS_FILE).exists()


def test_the_project_root_is_found_from_a_subfolder(tmp_path: Path) -> None:
    write(tmp_path, SETTINGS_FILE, "")
    deep: Path = tmp_path / "src" / "app"
    deep.mkdir(parents=True)
    assert find_repo(deep) == tmp_path.resolve()
