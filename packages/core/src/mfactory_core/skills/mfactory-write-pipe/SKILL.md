---
name: mfactory-write-pipe
description: Write or change an mfactory pipe - the steps a job goes through and where each outcome leads - in a project's factory/pipes/ folder. Use when the user wants to add, remove, reorder or switch off a step, put an approval in, limit a loop, open sub jobs for other teams, or make a new pipe.
---

# Write a pipe

Pipes live in the project's own repository, in `factory/pipes/*.yaml` (or `*.py`), not in the home. The project also needs
`factory/factory.toml`, which may hold just `schema = 1`; its `[run] pipe` names the default pipe.

## 1. Look first

If the project is on the platform, `list_pipes` and `show_pipe` give what it runs now. Else read `factory/pipes/`. With no
`default` there, the built-in pipe is used: intake, spec, approval, build, checks, review, approve, and a person merges.

## 2. Write it

Extend a pipe and say only what differs. Steps, and their keys, are merged by name:

```yaml
# factory/pipes/small-fix.yaml
pipes:
  small-fix:
    description: A small fix. No spec and nobody approves one.
    extends: factory:default
    steps:
      spec: { enabled: false, skip: DONE }
      spec-approval: { enabled: false, skip: APPROVE }
      gate: { enabled: false, skip: PASS }
```

Or write a whole one:

```yaml
# factory/pipes/triage.yaml
pipes:
  triage:
    description: Sort a ticket, and have a person answer what the agent cannot.
    start: ticket-triage
    escalate_to: escalated
    steps:
      ticket-triage:
        type: agent
        reads: [request, ask-author.md]
        on:
          ACCEPT: done
          NEEDS-INFO: { to: ask-author, max: 2 }
          REJECT: rejected
      ask-author:
        type: human
        who: author
        ask: needs an answer from the author
        shows: ticket-triage.md
        on:
          ANSWER: ticket-triage
          REJECT: rejected
      escalated:
        type: human
        who: maintainer
        ask: this job needs a maintainer
        on:
          RETRY: ticket-triage
          REJECT: rejected
```

- Each outcome under `on` leads to a step, or to `done`, `rejected` or `failed`.
- **Put `max` on every edge that goes back.** Without it two agents can send a job round for ever, and pay for each lap.
  When it is used up the job goes to `escalate_to`, which must be a human step that is switched on.
- A step that is switched off needs `skip`: the outcome it counts as.
- `reads` limits what an agent is given: `request`, and files of earlier steps such as `spec.md`.

## 3. Who does each step

| Type | Done by |
| --- | --- |
| `agent` | The agent named after the step. It must be a default one or deployed, with the outcomes under `on` |
| `review` | The agent `reviewer` |
| `human` | A person: `who` is `author`, `maintainer`, `operator` or a list of usernames |
| `jobs` | Sub jobs it opens, for other teams or pipes. `PASS` when all are done, else `FAIL` |
| `checks` | The platform: the repository's CI (`ci: wait`), then `commands`. A person, with neither |
| `merge`, `verify` | **A person, for now.** The platform does not run them yet: the job waits on the Jobs page |

`manual: true` gives any agent step to a person.

A `checks` step looks at the commit the job's build made. `commands` are shell lines run in the sandbox, in order, until
one fails; `timeout_minutes` is how long to wait for CI (60 when not given):

```yaml
      gate:
        type: checks
        ci: wait
        commands: ["npm ci", "npm test"]
        on: { PASS: review, FAIL: { to: build, max: 2 } }
```

When the repository has no CI, leave `ci` out and give `commands`: with `ci: wait` alone each job ends up waiting for a
person.

**These keys are accepted and do nothing today**: `role`, `instructions`, `instructions_file`, `writes`, `context`, `tools`,
`models`, `port`, `pr_ready` and `replies`. Do not use them to get a behaviour. What an agent does, with which model and
tools, is in its own `agent.yaml`: see the `mfactory-write-agent` skill.

## 4. Check it

In the project's repository, with the CLI's own loader. It prints each problem, or nothing:

```bash
uvx --from mfactory-cli python -c "from pathlib import Path; from mfactory_core.pipes import load_pipes; print(*load_pipes(Path('.')).problems, sep='\n')"
```

It cannot know which agents are deployed. Compare each `agent` step with `mfactory-cli agents list` in the home.

The platform reads the project's followed branch, so a pipe is live once it is merged there and the platform has looked
again, by default within a minute. Then `list_pipes` shows it, with any problem. A job that is already running keeps the
pipe it started with.

Changing the default pipe changes every new job, and removing an approval lets agents go on without a person: say both to
the user before you commit such a change.
