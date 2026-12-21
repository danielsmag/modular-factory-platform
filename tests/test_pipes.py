"""Pipes in factory/pipes/, written in YAML or Python (plan A0, D8)."""

from collections.abc import Sequence
from pathlib import Path
from textwrap import dedent

import pytest

from mfactory.sdk import Pipe, PipeDefinitionError, agent
from mfactory_core.bundles import load_bundles
from mfactory_core.pipes import PipeNotFoundError, PythonReader, dump_yaml, load_pipes, pipes_report
from mfactory_core.pipes.python_format import RunResult
from mfactory_core.repo_source import ProjectRows

REVIEW_YAML = """
pipes:
  review-only:
    description: An agent builds, a person reviews.
    start: build
    escalate_to: escalated
    steps:
      build:
        type: agent
        tools: [Edit, Bash]
        on:
          DONE: review
      review:
        type: human
        who: maintainer
        on:
          APPROVE: done
          CHANGES: { to: build, max: 3 }
      escalated:
        type: human
        who: maintainer
        on:
          DONE: done
"""

REVIEW_PY = """
from mfactory.sdk import Pipe, agent, human

with Pipe("review-only", description="An agent builds, a person reviews.", escalate_to="escalated"):
    build = agent("build", tools=("Edit", "Bash"))
    review = human("review", who="maintainer")
    escalated = human("escalated", who="maintainer")
    build.on("DONE", review)
    review.on("APPROVE", "done").on("CHANGES", build, max=3)
    escalated.on("DONE", "done")
"""


def write(repo: Path, name: str, text: str) -> Path:
    path: Path = repo / "factory" / "pipes" / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(dedent(text).lstrip())
    return path


# ---- Discovery and YAML ----------------------------------------------------


def test_the_built_in_pipe_is_there_without_a_pipes_folder(tmp_path: Path) -> None:
    pipes = load_pipes(tmp_path)
    assert pipes.problems == ()
    default = pipes.get("default")
    assert (default.file, default.start, default.escalate_to) == ("built-in", "intake", "escalated")
    assert default.steps["intake"].on["NEEDS-INFO"].max == 2


def test_a_yaml_pipe_extends_the_default_step_by_step(tmp_path: Path) -> None:
    write(
        tmp_path,
        "hotfix.yaml",
        """
        pipes:
          hotfix:
            extends: default
            steps:
              spec: { enabled: false, skip: DONE }
        """,
    )
    pipes = load_pipes(tmp_path)
    assert pipes.problems == ()
    hotfix, default = pipes.get("hotfix"), pipes.get("default")
    assert hotfix.file == "factory/pipes/hotfix.yaml"
    assert hotfix.steps["spec"].enabled is False and hotfix.steps["spec"].skip == "DONE"
    assert hotfix.steps["spec"].type == default.steps["spec"].type
    assert hotfix.digest != default.digest


def test_yaml_keeps_no_as_a_word_and_refuses_a_key_given_twice(tmp_path: Path) -> None:
    write(tmp_path, "words.yaml", REVIEW_YAML.replace("An agent builds, a person reviews.", "no"))
    write(tmp_path, "twice.yaml", "pipes:\n  a: {}\n  a: {}\n")
    pipes = load_pipes(tmp_path)
    assert pipes.get("review-only").description == "no"
    assert any("twice.yaml" in p and "given twice" in p for p in pipes.problems)


def test_files_starting_with_an_underscore_or_a_dot_are_not_pipes(tmp_path: Path) -> None:
    write(tmp_path, "_draft.yaml", "not: a pipe file")
    write(tmp_path, ".hidden.yaml", "not: a pipe file")
    write(tmp_path, "_helpers.py", "raise RuntimeError('never loaded as a pipe')")
    assert load_pipes(tmp_path).problems == ()


def test_a_name_declared_twice_names_both_files_whatever_their_format(tmp_path: Path) -> None:
    write(tmp_path, "a.yaml", REVIEW_YAML)
    write(tmp_path, "b.py", REVIEW_PY)
    pipes = load_pipes(tmp_path)
    assert pipes.problems == ('factory/pipes/b.py: pipe "review-only" is also declared in factory/pipes/a.yaml',)


def test_extends_problems_are_reported_and_the_pipe_left_out(tmp_path: Path) -> None:
    write(
        tmp_path,
        "bad.yaml",
        """
        pipes:
          one: { extends: two }
          two: { extends: one }
          lost: { extends: nowhere }
        """,
    )
    pipes = load_pipes(tmp_path)
    assert list(pipes.pipelines) == ["default"]
    assert any("loop: one -> two -> one" in p for p in pipes.problems)
    assert any('extends "nowhere", which is not a pipe' in p for p in pipes.problems)
    with pytest.raises(PipeNotFoundError, match="Pipes: default"):
        pipes.get("one")


# ---- Graph checks ----------------------------------------------------------

GRAPH_CASES: dict[str, tuple[str, str]] = {
    "edge to an unknown step": (
        """
        start: build
        escalate_to: escalated
        steps:
          build: { type: agent, on: { DONE: reviw } }
          escalated: { type: human, on: { DONE: done } }
        """,
        'the DONE edge points at unknown step "reviw". Steps: build, escalated; end states: done, failed, rejected',
    ),
    "step with no edges": (
        """
        start: build
        escalate_to: escalated
        steps:
          build: { type: agent }
          escalated: { type: human, on: { DONE: done } }
        """,
        'step "build" has no edges',
    ),
    "disabled step with no skip": (
        """
        start: build
        escalate_to: escalated
        steps:
          build: { type: agent, enabled: false, on: { DONE: done } }
          escalated: { type: human, on: { DONE: done } }
        """,
        'step "build" is off, so `skip` must name the outcome it continues with: DONE',
    ),
    "start names no step": (
        """
        start: intake
        escalate_to: escalated
        steps:
          build: { type: agent, on: { DONE: done } }
          escalated: { type: human, on: { DONE: done } }
        """,
        'start = "intake" is not a step',
    ),
    "escalate_to is not a human step": (
        """
        start: build
        escalate_to: build
        steps:
          build: { type: agent, on: { DONE: done } }
        """,
        'escalate_to = "build" must be an enabled human step',
    ),
    "escalate_to is a disabled human step": (
        """
        start: build
        escalate_to: escalated
        steps:
          build: { type: agent, on: { DONE: done } }
          escalated: { type: human, enabled: false, skip: DONE, on: { DONE: done } }
        """,
        'escalate_to = "escalated" must be an enabled human step',
    ),
    "unreachable step": (
        """
        start: build
        escalate_to: escalated
        steps:
          build: { type: agent, on: { DONE: done } }
          orphan: { type: agent, on: { DONE: done } }
          escalated: { type: human, on: { DONE: done } }
        """,
        'step "orphan" can\'t be reached from start = "build"',
    ),
    "loop with no max": (
        """
        start: build
        escalate_to: escalated
        steps:
          build: { type: agent, on: { READY: gate } }
          gate: { type: checks, on: { PASS: done, FAIL: build } }
          escalated: { type: human, on: { DONE: done } }
        """,
        "the loop build -> gate -> build has no edge with max",
    ),
    "loop through a disabled step ignores its max": (
        """
        start: build
        escalate_to: escalated
        steps:
          build: { type: agent, on: { READY: gate } }
          gate: { type: checks, enabled: false, skip: FAIL, on: { PASS: done, FAIL: { to: build, max: 2 } } }
          escalated: { type: human, on: { DONE: done } }
        """,
        "the loop build -> gate -> build has no edge with max",
    ),
}


@pytest.mark.parametrize("case", list(GRAPH_CASES))
def test_a_broken_graph_is_reported_and_the_pipe_left_out(tmp_path: Path, case: str) -> None:
    body, expected = GRAPH_CASES[case]
    indented: str = "\n".join("    " + line for line in dedent(body).splitlines())
    write(tmp_path, "broken.yaml", "pipes:\n  broken:\n" + indented)
    pipes = load_pipes(tmp_path)
    assert list(pipes.pipelines) == ["default"]
    assert [p for p in pipes.problems if expected in p], pipes.problems
    assert all(p.startswith('factory/pipes/broken.yaml: pipe "broken"') for p in pipes.problems)


def test_a_loop_through_a_human_step_or_an_edge_with_max_is_finite(tmp_path: Path) -> None:
    write(tmp_path, "review.yaml", REVIEW_YAML)  # build -> review -> build, through a person
    write(
        tmp_path,
        "gated.yaml",
        """
        pipes:
          gated:
            start: build
            escalate_to: escalated
            steps:
              build: { type: agent, on: { READY: gate } }
              gate: { type: checks, on: { PASS: done, FAIL: { to: build, max: 2 } } }
              escalated: { type: human, on: { DONE: done } }
        """,
    )
    pipes = load_pipes(tmp_path)
    assert pipes.problems == ()
    assert set(pipes.pipelines) == {"default", "review-only", "gated"}


def test_a_hand_merge_reaches_the_step_after_a_disabled_merge(tmp_path: Path) -> None:
    write(
        tmp_path,
        "merge.yaml",
        """
        pipes:
          by-hand:
            start: build
            escalate_to: escalated
            steps:
              build: { type: agent, on: { READY: merge } }
              merge: { type: merge, enabled: false, skip: MERGED, on: { MERGED: verify, FAILED: escalated } }
              verify: { type: verify, on: { PASS: done, FAIL: failed, BLOCKED: escalated } }
              escalated: { type: human, on: { DONE: done } }
        """,
    )
    assert load_pipes(tmp_path).problems == ()


def test_an_extending_pipe_is_checked_once_merged(tmp_path: Path) -> None:
    write(
        tmp_path,
        "lint.yaml",
        """
        pipes:
          lint:
            extends: factory:default
            steps:
              lint: { type: checks, on: { PASS: review, FAIL: { to: build, max: 2 } } }
        """,
    )
    pipes = load_pipes(tmp_path)
    assert "lint" not in pipes.pipelines
    assert pipes.problems == (
        'factory/pipes/lint.yaml: pipe "lint" step "lint" can\'t be reached from start = "intake". '
        "Point an edge at it, or set enabled: false",
    )


# ---- Python ----------------------------------------------------------------


def test_the_same_pipe_in_yaml_and_python_has_one_digest(tmp_path: Path) -> None:
    yaml_repo, python_repo = tmp_path / "y", tmp_path / "p"
    write(yaml_repo, "review.yaml", REVIEW_YAML)
    write(python_repo, "review.py", REVIEW_PY)
    from_yaml, from_python = load_pipes(yaml_repo), load_pipes(python_repo)
    assert from_yaml.problems == () and from_python.problems == ()
    assert from_python.get("review-only").digest == from_yaml.get("review-only").digest


def test_a_python_pipe_prints_as_yaml_that_loads_back_the_same(tmp_path: Path) -> None:
    write(tmp_path / "p", "review.py", REVIEW_PY)
    pipe = load_pipes(tmp_path / "p").get("review-only")
    write(tmp_path / "y", "review.yaml", dump_yaml(pipe))
    assert load_pipes(tmp_path / "y").get("review-only").digest == pipe.digest


def test_a_python_file_builds_many_pipes_with_its_helpers(tmp_path: Path) -> None:
    write(tmp_path, "_services.py", "SERVICES = ('billing', 'auth')\n")
    steps: Path = tmp_path / "factory" / "steps"
    steps.mkdir(parents=True)
    (steps / "prompts.py").write_text("def scope(svc):\n    return f'Only touch services/{svc}/.'\n")
    write(
        tmp_path,
        "services.py",
        """
        from _services import SERVICES
        from steps.prompts import scope
        from mfactory.sdk import Pipe, agent, override

        for svc in SERVICES:
            with Pipe(f"{svc}-hotfix", extends="default"):
                override("spec", enabled=False, skip="DONE")
                override("build", context=scope(svc))
        """,
    )
    pipes = load_pipes(tmp_path)
    assert pipes.problems == ()
    assert list(pipes.pipelines) == ["default", "billing-hotfix", "auth-hotfix"]
    assert pipes.get("auth-hotfix").steps["build"].options["context"] == "Only touch services/auth/."


def test_a_python_file_that_crashes_hangs_or_prints_breaks_only_itself(tmp_path: Path) -> None:
    write(tmp_path, "crash.py", "x = 1\nraise ValueError('bad pipe')\n")
    write(tmp_path, "hang.py", "import time\ntime.sleep(60)\n")
    write(tmp_path, "noisy.py", "print('hello from a pipe file')\n" + REVIEW_PY)
    pipes = load_pipes(tmp_path, timeout=2)
    assert "review-only" in pipes.pipelines
    assert "factory/pipes/crash.py: ValueError (line 2): bad pipe" in pipes.problems
    assert "factory/pipes/hang.py: took longer than 2s to load, so it was stopped" in pipes.problems


def test_a_python_pipe_file_cannot_read_the_callers_environment(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("MF_SECRET", "s3cret")
    write(
        tmp_path,
        "env.py",
        """
        import os
        from mfactory.sdk import Pipe
        with Pipe("env", extends="default", description=os.environ.get("MF_SECRET", "unseen")):
            pass
        """,
    )
    assert load_pipes(tmp_path).get("env").description == "unseen"


def test_a_python_pipe_is_checked_against_the_same_schema(tmp_path: Path) -> None:
    write(
        tmp_path,
        "odd.py",
        """
        from mfactory.sdk import Pipe, agent
        with Pipe("odd", escalate_to="escalated"):
            agent("build", colour="blue")
        """,
    )
    pipes = load_pipes(tmp_path)
    assert "odd" not in pipes.pipelines
    assert any("odd.py" in p and "colour" in p for p in pipes.problems)


# ---- The Python API in process ---------------------------------------------


def test_a_step_outside_a_pipe_is_refused() -> None:
    with pytest.raises(PipeDefinitionError, match=r"inside `with Pipe"):
        agent("build")


def test_the_python_api_refuses_what_yaml_could_not_hold() -> None:
    with Pipe("p") as pipe:
        build = agent("build")
        with pytest.raises(PipeDefinitionError, match='already has a step "build"'):
            agent("build")
        build.on("DONE", "done")
        with pytest.raises(PipeDefinitionError, match="already has an edge for DONE"):
            build.on("DONE", "elsewhere")
    with pytest.raises(PipeDefinitionError, match="needs `extends=`"):
        pipe.override("build", context="x")
    assert pipe.declaration() == {"start": "build", "steps": {"build": {"type": "agent", "on": {"DONE": "done"}}}}


# ---- The cache ---------------------------------------------------------------


class CountingRunner:
    """Answers with one pipe and reports ``helper`` as imported."""

    def __init__(self, helper: Path) -> None:
        self.helper = helper
        self.calls = 0

    def run(self, path: Path, roots: Sequence[Path], timeout: float) -> RunResult:
        self.calls += 1
        document = {"pipes": {"p": {"extends": "default"}}}
        return RunResult(document=document, imports=(self.helper,))


def test_a_python_file_runs_again_only_when_it_or_a_helper_changes(tmp_path: Path) -> None:
    pipe_file, helper = tmp_path / "p.py", tmp_path / "_helper.py"
    pipe_file.write_text("# v1")
    helper.write_text("# v1")
    runner = CountingRunner(helper)
    reader = PythonReader((tmp_path,), runner=runner)
    for _ in range(3):
        assert reader.read(pipe_file, "p.py").errors == ()
    assert runner.calls == 1
    helper.write_text("# v2")
    reader.read(pipe_file, "p.py")
    pipe_file.write_text("# v2")
    reader.read(pipe_file, "p.py")
    assert runner.calls == 3


# ---- The dashboard's view of the pipes -------------------------------------


def test_the_report_lists_every_pipe_file_and_problem_for_the_banner(tmp_path: Path) -> None:
    write(tmp_path, "review.yaml", REVIEW_YAML)
    write(tmp_path, "broken.yaml", "pipes:\n  broken: { extends: nowhere }\n")
    write(tmp_path, "typo.yaml", "pipes: [not, a, mapping]\n")
    report = pipes_report(load_pipes(tmp_path), "factory/pipes", "default")

    assert (report.folder, report.default, report.ask, report.legacy) == ("factory/pipes", "default", False, False)
    assert [p.name for p in report.pipelines] == ["default", "review-only"]
    assert [(f.path, f.names, bool(f.errors)) for f in report.files] == [
        ("factory/pipes/broken.yaml", ["broken"], False),
        ("factory/pipes/review.yaml", ["review-only"], False),
        ("factory/pipes/typo.yaml", [], True),
    ]
    assert len(report.problems) == 2
    assert any('extends "nowhere"' in p for p in report.problems)
    assert any(p.startswith("factory/pipes/typo.yaml:") for p in report.problems)


def test_the_report_draws_each_pipe_and_prints_its_yaml(tmp_path: Path) -> None:
    write(tmp_path, "review.yaml", REVIEW_YAML)
    report = pipes_report(load_pipes(tmp_path), "factory/pipes", "missing")
    review = report.pipelines[1]

    assert report.default is None and report.problems == []
    assert (review.file, review.start, review.escalate_to, review.steps) == (
        "factory/pipes/review.yaml",
        "build",
        "escalated",
        3,
    )
    assert review.yaml.startswith("pipes:\n  review-only:\n")
    assert review.graph["end_states"] == ["done", "failed", "rejected"]
    assert review.graph["steps"][1] == {
        "name": "review",
        "type": "human",
        "enabled": True,
        "skip": None,
        "who": "maintainer",
        "edges": [{"outcome": "APPROVE", "to": "done", "max": None}, {"outcome": "CHANGES", "to": "build", "max": 3}],
    }


# ---- A bundle's pipes ------------------------------------------------------


def test_a_project_sees_its_bundles_pipes_and_its_own_win(tmp_path: Path) -> None:
    home, repo = tmp_path / "home", tmp_path / "repo"
    (home / "bundles" / "acme").mkdir(parents=True)
    (home / "bundles" / "acme" / "bundle.yaml").write_text(
        "default_pipe: hotfix\nprojects:\n  api:\n    repo: acme/api\n"
    )
    bundle_pipes = home / "bundles" / "acme" / "pipes"
    bundle_pipes.mkdir()
    (bundle_pipes / "pipes.yaml").write_text(
        "pipes:\n"
        "  hotfix:\n    extends: default\n    description: From the bundle.\n"
        "    steps:\n      spec: { enabled: false, skip: DONE }\n"
        "  shared:\n    extends: default\n    description: From the bundle.\n"
    )
    write(
        repo,
        "own.yaml",
        """
        pipes:
          shared:
            extends: default
            description: From the repository.
          hotfix:
            extends: bundle:hotfix
            description: Hotfix, and one more step off.
            steps:
              review: { enabled: false, skip: PASS }
        """,
    )
    bundle = load_bundles(home).bundles["acme"]
    rows = ProjectRows()

    seen = rows.pipeline(repo, {}, "shared", bundle)
    assert (seen.description, seen.file) == ("From the repository.", "factory/pipes/own.yaml")
    hotfix = rows.pipeline(repo, {}, "hotfix", bundle)
    assert hotfix.steps["spec"].enabled is False and hotfix.steps["review"].enabled is False
    assert hotfix.description == "Hotfix, and one more step off."
    assert rows.pipeline(repo, {}, None, bundle).name == "hotfix"  # the bundle's default_pipe

    only_bundle = tmp_path / "plain"
    assert rows.pipeline(only_bundle, {}, "shared", bundle).file == "bundles/acme/pipes/pipes.yaml"
    assert rows.pipeline(only_bundle, {}, None, bundle).file == "bundles/acme/pipes/pipes.yaml"
    with pytest.raises(PipeNotFoundError):
        rows.pipeline(only_bundle, {}, "hotfix")  # a project in no bundle does not see it
