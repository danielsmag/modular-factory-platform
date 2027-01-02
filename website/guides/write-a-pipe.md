# Write a pipe

Pipes live in the project's repository, under `factory/pipes/`. The project needs `factory/factory.toml` (it may hold just `schema = 1`) and that folder.

## Copy the default

A project's `default` pipe is the one a job runs when none is named. Start from the platform's built-in pipe, then add a step, switch one off, or change an edge.

```yaml
# factory/pipes/default.yaml
pipes:
  default:
    description: Intake, spec, build, checks, review and approval, then a person merges.
    start: intake
    escalate_to: escalated
    steps:
      intake:
        type: agent
        on:
          ACCEPT: spec
          NEEDS-INFO: { to: ask-author, max: 2 }
          REJECT: rejected
      spec:
        type: agent
        on:
          DONE: spec-approval
      spec-approval:
        type: human
        skip: APPROVE
        who: maintainer
        ask: approve the spec
        shows: spec.md
        on:
          APPROVE: build
          CHANGES: { to: spec, max: 3 }
          REJECT: rejected
      build:
        type: agent
        port: true
        pr: draft
        rules: [AGENTS.md, "user:CLAUDE.md"]
        on:
          READY: gate
          BLOCKED: escalated
```

The rest of the built-in pipe is in the platform. The Pipelines page shows a broken file.

## Extend in Python

```python
# factory/pipes/services.py
from mfactory.sdk import Pipe, override

for svc in ("billing", "auth"):
    with Pipe(f"{svc}-hotfix", extends="default"):
        override("spec", enabled=False, skip="DONE")
        override("build", context=f"Only touch services/{svc}/.")
```

Install the SDK where your editor and tests run:

```bash
pip install "mfactory-sdk==X.Y.Z"
```

## Test the declaration

```python
from mfactory.sdk.testing import pipes_in

def test_every_area_gets_a_pipe():
    pipes = pipes_in("factory/pipes/areas.py")
    assert set(pipes) == {"web-change", "docs-change"}
```

`pipes_in` returns what the file declares. The schema checks are the platform's.

## After you push

The platform reads `factory/` from the followed branch, at most once per `[refresh] seconds`. A job keeps the pipe it started with.

::: tip Coding tool
`mfactory-cli skills install` adds `mfactory-write-pipe`, which writes a pipe in a project's repository.
:::

## Next

- [Pipes](/concepts/pipes)
- [SDK](/reference/sdk)
