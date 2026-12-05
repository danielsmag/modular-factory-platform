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

| Module | What it holds |
| --- | --- |
| `mfactory.sdk` | `Pipe`, `agent`, `human`, `step`, `override`, `StepRef`, `Project`, and the errors |
| `mfactory.sdk.pipes` | The pipe builder |
| `mfactory.sdk.projects` | The project builder |
| `mfactory.sdk.runner` | Runs one user file in its own process and prints its declaration as JSON. The platform starts it; user files never import it |

The SDK only builds declarations. Core (`mfactory-core`) checks them against its schemas, resolves
them and runs them. Keeping the two apart means a user file depends on a small package that rarely
changes, and the process that runs a user file loads none of the platform.

The old paths `mfactory_core.pipes` and `mfactory_core.projects` still export these names, so
existing files keep loading.
