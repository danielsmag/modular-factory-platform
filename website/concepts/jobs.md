# Jobs

A job is one run of a pipe. PostgreSQL is the only record of a job. A job keeps the pipe declaration it started with.

## Keys

A job is named by its key, `MF-57`, made from its id and unique across the platform. MCP tools and the API take the id or the key: `57` or `MF-57`.

When the job came from an issue, it keeps the issue's number, link and author. An issue gives one job, ever.

## How a job moves

The engine decides where a job goes: start, an outcome, escalate. The API and the worker follow the same rules.

- `done`, `rejected` and `failed` finish it
- a human step waits until someone answers
- a worker claims an `agent`, `review` or `jobs` step, runs it, and moves the job on the `OUTCOME:` the answer ends with
- a step the worker cannot run waits, with the reason in the job's note, and is looked at again after 5 minutes

A run that fails is retried after 30 s, then 60 s. The third failure sends the job to `escalate_to`.

## Files and traces

Each agent step saves its answer as `<step>.md`. A `write` workspace also saves `diff.md`. The job page shows the live trace: the model's text, each tool call, and what was committed.

## Sub jobs

A job may open others, one level, and waits until all are `done`. A `jobs` step opens them from the pipe:

```yaml
approvals:
  type: jobs
  open:
    - { title: DevOps review, team: devops, shows: spec.md }
    - { title: Security review, team: ciso, shows: spec.md }
  on:
    PASS: build
    FAIL: escalated
```

With `choose`, an earlier agent step picks which entries are opened.

## Priority

A job is urgent, high, normal or low, and normal unless you say otherwise. Anyone who sees an open job may change it. Workers take the most urgent job first, and of those the one that has been ready longest; an agent already at work is not interrupted. While urgent jobs keep coming, a low one may wait long.

A sub job starts with the priority of the job that opened it. Changing that job later does not change its sub jobs. A job from an issue or a ticket starts as normal.

## Effort

Effort is how hard the job's agents think before they answer: the model's default, low, medium or high. Lower mostly costs less, and may do worse on hard work. Anyone who sees an open job may change it, and the job's next agent run uses it; an agent already at work does not change.

The default is the model's own. For Claude Sonnet 5.5, which the default agents use, it is high. For Claude Opus 5.6, Sonnet 5.6 and Haiku 5.5 it is medium, so high costs more there.

Some models take no effort, such as most local ones. They run as always, and the run's trace says the effort was not used. Agents that run elsewhere do not get it. A sub job starts with the effort of the job that opened it.

## Wait, assignee, continue

A job can wait for a user, a team, or another job. While it waits, no worker claims it. Waiting for a user or a team needs sign-in.

## Next

- [First job](/get-started/first-job)
- [Web UI](/guides/web-ui)
- [Scheduler](/operations/scheduler)
