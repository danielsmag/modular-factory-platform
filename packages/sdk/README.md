# sdk

What user files import, as Airflow 3 DAG files import `airflow.sdk`. Distribution `mfactory-sdk`,
imported as `mfactory.sdk`. Standard library only.

```python
# factory/pipes/services.py
from mfactory.sdk import Pipe, override

for svc in ("billing", "auth"):
    with Pipe(f"{svc}-hotfix", extends="default"):
        override("spec", enabled=False, skip="DONE")
```

```python
# projects/frontend.py, in the home repository
from mfactory.sdk import Project

for name in ("web", "admin"):
    Project(f"acme/{name}", tags=["frontend"], teams=["acme/web"])
```

```python
# agents/triage/tools.py, in the home repository
from mfactory.sdk import Connection


def lookup_ticket(ticket_id: str) -> str:
    """The title and body of a ticket, given its id."""
    jira = Connection.get("jira_default")  # as airflow.sdk.Connection.get
    token = jira.value("token")
    ...
```

`Connection.get` reads the platform's connections when the worker runs the tool. Elsewhere, as in
`mfactory-cli eval` or your tests, it reads `MFACTORY_CONN_<ID>`:
`MFACTORY_CONN_JIRA_DEFAULT='{"conn_type": "jira", "token": "..."}'`. Call it inside a tool, not at the
top of a pipe or project file: those are read in a process with no connections.

| Module | What it holds |
| --- | --- |
| `mfactory.sdk` | `Pipe`, `agent`, `human`, `step`, `override`, `StepRef`, `Project`, `Connection`, and the errors |
| `mfactory.sdk.connections` | `Connection.get(id)`: a connection made in Settings → Connections, for an agent's `tools.py` |
| `mfactory.sdk.pipes` | The pipe builder |
| `mfactory.sdk.projects` | The project builder |
| `mfactory.sdk.testing` | `pipes_in(path)` and `projects_in(path)`: what one of your files declares, for your own tests |
| `mfactory.sdk.runner` | Runs one user file in its own process and prints its declaration as JSON. The platform starts it; user files never import it |

## In your project

Install the SDK where your editor and tests run, so they know `Pipe`, `agent` and the rest. It
ships typed (`py.typed`), so pyright and mypy check your calls. Use the version of the platform
image you run (it is in your `docker-compose.yaml`):

```bash
pip install "mfactory-sdk==X.Y.Z"
```

Then test your files as `dag.test()` tests a DAG. The file runs in the test's process, with the
import path the platform gives it (its folder and the one above), so errors keep their traceback:

```python
# tests/test_pipes.py
from mfactory.sdk.testing import pipes_in


def test_every_area_gets_a_pipe():
    pipes = pipes_in("factory/pipes/areas.py")
    assert set(pipes) == {"web-change", "docs-change"}
    assert "web/" in pipes["web-change"]["steps"]["build"]["context"]
```

`pipes_in` returns what the file declares, as YAML would hold it. The schema checks are the
platform's: the web page shows a broken file under Pipelines.

The SDK only builds declarations. Core (`mfactory-core`) checks them against its schemas, resolves
them and runs them. Keeping the two apart means a user file depends on a small package that rarely
changes, and the process that runs a user file loads none of the platform.

The old paths `mfactory_core.pipes` and `mfactory_core.projects` still export these names, so
existing files keep loading.
