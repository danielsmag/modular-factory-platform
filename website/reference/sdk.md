# SDK

What user files import, as Airflow 3 DAG files import `airflow.sdk`. Distribution `mfactory-sdk`, imported as `mfactory.sdk`. Standard library only.

Install the version of the platform image you run:

```bash
pip install "mfactory-sdk==X.Y.Z"
```

It ships typed (`py.typed`).

## Pipe

```python
from mfactory.sdk import Pipe, override

for svc in ("billing", "auth"):
    with Pipe(f"{svc}-hotfix", extends="default"):
        override("spec", enabled=False, skip="DONE")
```

## Project

```python
from mfactory.sdk import Project

for name in ("web", "admin"):
    Project(f"acme/{name}", tags=["frontend"], teams=["acme/web"])
```

## Connection

```python
from mfactory.sdk import Connection

def lookup_ticket(ticket_id: str) -> str:
    """The title and body of a ticket, given its id."""
    jira = Connection.get("jira_default")
    token = jira.value("token")
    ...
```

`Connection.get` reads the platform's connections when the worker runs the tool. Elsewhere, as in `mfactory-cli eval` or your tests, it reads `MFACTORY_CONN_<ID>`:

```bash
MFACTORY_CONN_JIRA_DEFAULT='{"conn_type": "jira", "token": "..."}'
```

Call it inside a tool, not at the top of a pipe or project file: those are read in a process with no connections.

## Modules

| Module | What it holds |
| --- | --- |
| `mfactory.sdk` | `Pipe`, `agent`, `human`, `step`, `override`, `StepRef`, `Project`, `Connection`, and the errors |
| `mfactory.sdk.connections` | `Connection.get(id)` |
| `mfactory.sdk.pipes` | The pipe builder |
| `mfactory.sdk.projects` | The project builder |
| `mfactory.sdk.testing` | `pipes_in(path)` and `projects_in(path)` |
| `mfactory.sdk.runner` | Runs one user file in its own process. The platform starts it; user files never import it |

## Tests

```python
from mfactory.sdk.testing import pipes_in

def test_every_area_gets_a_pipe():
    pipes = pipes_in("factory/pipes/areas.py")
    assert set(pipes) == {"web-change", "docs-change"}
```

The SDK only builds declarations. Core checks them against its schemas, resolves them and runs them.
