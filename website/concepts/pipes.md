# Pipes

A pipe is a pipeline declaration, as a DAG is in Airflow. The platform reads a project's `factory/pipes/` folder. Every `*.yaml`, `*.yml` and `*.py` file directly in it is a pipe file. A name starting with `_` or `.` is skipped.

Both formats produce the same declaration. The built-in `default` is used when the project declares none.

## Steps and outcomes

Each step names its type and where each outcome leads. `max` on an edge is a loop limit: when it is used up the job goes to `escalate_to`.

```yaml
pipes:
  default:
    description: Intake, spec, build, then a person merges.
    start: intake
    escalate_to: escalated
    steps:
      intake:
        type: agent
        on:
          ACCEPT: spec
          NEEDS-INFO: { to: ask-author, max: 2 }
          REJECT: rejected
      ask-author:
        type: human
        who: author
        ask: needs an answer from the author
        shows: intake.md
        on:
          ANSWER: intake
          REJECT: rejected
```

A switched-off step (`enabled: false`) is passed by its `skip` edge.

## Step types

| Type | What happens |
| --- | --- |
| `agent` | The worker runs the deployed agent named after the step |
| `human` | A person answers on the page, or the author replies on the issue |
| `review` | The worker runs `reviewer` |
| `jobs` | The worker opens sub jobs and waits until they end |
| `checks`, `merge`, `verify` | No worker runs these yet. The job waits for a person |

A step with `manual: true` is not claimed by a worker. The job waits there for a person.

## What an agent is given

An agent step may say what its agent is given:

```yaml
approve:
  type: agent
  reads: [request, spec.md, review.md]
  on:
    APPROVE: ready-to-merge
    ESCALATE: escalated
```

`request` is the job's own text. The other names are files of earlier steps, or `diff.md`, `sub-jobs.md`, `waiting.md`. `[]` gives only what the pipe adds for the step.

## Python

```python
# factory/pipes/services.py
from mfactory.sdk import Pipe, override

for svc in ("billing", "auth"):
    with Pipe(f"{svc}-hotfix", extends="default"):
        override("spec", enabled=False, skip="DONE")
        override("build", context=f"Only touch services/{svc}/.")
```

A Python file only builds pipes. It runs in its own process, with no inherited environment.

## Next

- [Write a pipe](/guides/write-a-pipe)
- [Jobs](/concepts/jobs)
- [SDK](/reference/sdk)
