# core

The domain library: pipes, the engine, contracts and rules, python steps, job state and claims.
Every other package calls core; none holds rules of its own.

Plan items: A0 pipes folder, A1 contracts and rules, A2 python steps, A3 shared state and handoff.

Status: started. It holds `Settings`, what the dashboard reads (`Projects`, `Queue`, `Planner`,
the `DashboardSource` protocol and `EmptyDashboardSource`), and pipes. The engine and state are not here yet.

## Pipes

`mfactory_core.pipes` reads a project's `factory/pipes/` folder, as Airflow reads its DAG folder. Every
`*.yaml`, `*.yml` and `*.py` file directly in it is a pipe file; a name starting with `_` or `.` is skipped,
so helpers can sit next to the pipes.

```python
# factory/pipes/services.py
from mfactory_core.pipes import Pipe, override

for svc in ("billing", "auth"):
    with Pipe(f"{svc}-hotfix", extends="default"):
        override("spec", enabled=False, skip="DONE")
        override("build", context=f"Only touch services/{svc}/.")
```

- Both formats produce the same declaration, checked against `pipes/schema/pipe.schema.json` and resolved
  into `Pipeline` objects (`extends` merged step by step). The built-in `default` is used when the project
  declares none.
- A Python file only builds pipes. It runs in its own process (`python -I`, no inherited environment, a
  time limit), and is cached by its content and the helpers it imports (plan D8).
- `Pipeline.digest` is the same for the same pipe in either format; `dump_yaml` prints any pipe as YAML.
- `load_pipes(repo)` reads the main checkout. Never point it at a job's worktree, which agents edit.

## Settings

`mfactory_core.config` reads `factory/factory.toml`. Each layer overrides the one before, setting by
setting: the defaults (declared on `FactorySettings`), `factory/factory.toml` (committed),
`factory/factory.local.toml` (personal, git-ignored), then environment variables
`MFACTORY_<SECTION>_<KEY>`. `LoadedSettings.sources` says where each value came from. A new setting is a
field on a section dataclass, with its default and help text; the starter file and the checks follow
from it.

`mfactory_core.project.init_project` writes the starter files (`starter/` mirrors the project layout).

Core uses the standard library plus PyYAML, so any package can import it. Its types are plain frozen
dataclasses; FastAPI serializes them as they are.

A member of the uv workspace: `uv sync --all-packages` at the repository root installs it.
