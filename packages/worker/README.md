# worker

`mfactory-worker`, the compose file's worker service. It runs the agents of a job's steps, including the one that
builds; the API and the engine in `mfactory_core.jobs` do everything else ([docs/jobs-plan.md](../../docs/jobs-plan.md)).

A job in PostgreSQL is waiting at a step. The worker:

1. **claims** the most urgent running job, and of those the one ready longest, at an `agent`, `review`, `checks` or `jobs` step (`FOR UPDATE SKIP LOCKED`, so two workers never
   take the same one). The claim is a lease it renews while it works;
2. finds the step's agent: the **latest deployment** of the agent named after the step (a `review` step runs
   `reviewer`), else the default agent of that name. A draft in the home is never used;
3. runs it once with LangGraph, giving it the job's text and what the earlier steps wrote, at the job's `effort` when
   the model takes one ([ADR 0046](../../docs/adr/0046-job-effort.md)). The trace says whether it did;
4. saves its answer as `<step>.md`, and moves the job with the engine on the `OUTCOME:` the answer ends with. The
   tokens the run used are kept on the job's history entry.

A `jobs` step has no agent (`jobs_step.py`): the worker opens its sub jobs, the job waits, and when they have all ended a
worker takes the step again and reports `PASS` or `FAIL` ([ADR 0022](../../docs/adr/0022-sub-jobs.md)). With `choose`, an earlier agent step picks which
ones: its answer needs an `OPEN:` line ([ADR 0023](../../docs/adr/0023-agents-pick-sub-jobs.md)).

An agent whose step leads to a maintainer's approval is also told of the other projects and the teams, and may propose
sub jobs for them in a `sub-jobs` block. The worker checks the block; the approval opens them
([ADR 0024](../../docs/adr/0024-agents-propose-sub-jobs.md)).

While the agent runs, the worker writes what it does to the job's trace (`trace_writer.py`): its text as it is written
(at most four writes a second), each tool call and its answer, and what is committed or opened. A page reads it live from
the API. A trace that cannot be written is logged and the run goes on.

With `OTEL_EXPORTER_OTLP_ENDPOINT` set, the worker also sends each run to that OTLP backend as spans (`otel.py`): names,
timings, tokens, cost and status, and the text and the tools' input and output only with `[trace] otlp_content = true`,
redacted. Without it nothing is exported and the SDK is not loaded. See [ADR 0006](../../docs/adr/0006-tracing.md).

LangGraph works inside that one run. It never sees the pipe, and the job's step is not LangGraph state.

A step it cannot run **waits instead of failing**, with the reason in the job's `note`, and is looked at again after
5 minutes, so a later deploy is picked up: no agent has that name, the agent's model has no key (a connection in
Settings, or `ANTHROPIC_API_KEY` / `OPENAI_API_KEY`: the note says which), or the agent works on the project's files and
there is no sandbox token or no such project in the home. A run that fails (a model error, no `OUTCOME:` line, an outcome the step does not take) is
retried after 30 s, then 60 s; the third failure sends the job to `escalate_to` with the error as the reason. A worker
that dies leaves its job after the lease (2 minutes) and the next claim retries it.

If a person moves the job while the agent runs, the worker's save fails the version check and its result is dropped.

One job at a time per process. For more, `docker compose up -d --scale mfactory-worker=2`.

It needs `MFACTORY_DATABASE_URL`, a model key for the default agents, and the home (as the scheduler does: it reads the
projects, the connections and `platform.toml`). It is in the platform image, where LangGraph is installed; nothing else
there imports it.

## Questions about a run

Someone may ask a job's agent about a run (the MCP tool `ask_agent`, [ADR 0032](../../docs/adr/0032-ask-a-jobs-agent.md); kept in `mfactory_job_questions`). The worker answers on a
second thread (`answers.py`), so a question does not wait for a long build. It starts the agent again for that one
answer, with its prompt and model as they were when the run started, what the step was given, the run's trace and the
earlier questions of the conversation. The run has no tools, workspace or connections. The agent does not remember: it
reads the record and explains it. The answer is not a file of the job and no step reads it, and its tokens and cost are
kept on the question, not on the job. A question is tried once: one that fails, or that a stopped worker held for 10
minutes, is `failed` with the reason.

## Budgets

Before a run the worker asks whether the job's project or the organization has reached its monthly budget
([ADR 0045](../../docs/adr/0045-monthly-budgets.md)). If so the step waits with the reason, as one that cannot run does,
and is looked at again every 5 minutes. A question to an agent or to the planner fails with the reason. Agents that run
elsewhere are not held back: what they cost is not known.

## The planner

People ask the `planner` agent about their projects and jobs in the page's Planner panel
([ADR 0036](../../docs/adr/0036-the-planner.md); kept in `mfactory_planner_messages`). The worker answers on a third
thread (`planner.py`). It looks up what the person who asked may see at that moment, and gives the agent the tools of
`mfactory_core.planner.tools` for that person: they read what the person sees, and change jobs as the person may on the
page, at most 5 changes a message, each in the job's log ([ADR 0037](../../docs/adr/0037-the-planner-changes-jobs.md)).
The home's policies are asked about each call, a change's with the project, pipe and teams of its job. Each tool call is
kept on the message as it is made, for the page to show. A message is tried once: one that fails, or that a stopped worker held for 15 minutes, is `failed`
with the reason. `[planner] enabled = false` starts no thread.

The scheduler also asks it to compare the open jobs ([ADR 0038](../../docs/adr/0038-the-planner-compares-open-jobs.md)).
Such a scan has a thread of its own, so a chat does not wait for it. It sees every job, and its tools only read jobs and
report findings. A failed scan is asked for again when the next one is due.

People's scheduled questions have a thread of their own too
([ADR 0039](../../docs/adr/0039-scheduled-questions-to-the-planner.md)). One is answered as its owner, with the tools
that only read. So is what a coding tool asks over MCP ([ADR 0040](../../docs/adr/0040-ask-the-planner-over-mcp.md)).

## An agent that uses other systems

For an agent with `connections` in its `agent.yaml`, the worker opens each one's MCP server for the run
(`agent_connections.py`) and gives the agent its tools, with or without a workspace. When the job's repository is not
private, the job is first marked so that the platform puts none of its agents' text on GitHub
([ADR 0025](../../docs/adr/0025-agents-use-other-systems.md)). The connections' tokens are removed from the trace.

`github`, `github_app` and `jira` connections use their system's hosted MCP server. From a GitHub App the worker asks
for a token for each run that only reads the job's repository
([ADR 0026](../../docs/adr/0026-agents-use-github-and-jira.md)).

## An agent that runs elsewhere

For an agent with `a2a` in its `agent.yaml`, the worker sends the step's input to it over A2A, keeps the id of its task
on the run, and gives the job back (`remote_step.py`). It asks about the task again after 5 seconds, then after twice
as long each time, up to a minute, so no worker is held while the agent works
([ADR 0030](../../docs/adr/0030-remote-agents.md)). The job waits, with the reason, when the step has no `reads`, the
connection or the agent's card cannot be read, or a policy refuses `a2a__<connection id>`. An idle worker cancels the
tasks of jobs that have left their step.

## An agent that works on the project's files

An agent with `workspace: read` or `write` in its `agent.yaml` (the default `build` agent has `write`) runs through
`WorkspaceRuns` (`workspace_runs.py`). For a step of that kind, the worker:

1. opens a **workspace** in the sandbox at the job's branch `factory/MF-<id>`, else the project's branch, else the
   repository's default branch;
2. runs the agent with the workspace tools, the step's `rules` files named in its input, and the repository's own
   instructions, skills, rules, hooks and plugins ([packages/agents](../agents/README.md#a-projects-own-skills-rules-and-hooks)); the run's
   trace says which it found, and which it could not use;
3. for `write`, when the agent says anything but `BLOCKED` and changed files, commits them to the job's branch through
   GitHub's API, and keeps the branch and the commit on the job as soon as they exist;
4. the first time, opens a pull request from the branch, as the step's `pr` says (`draft`, the default, `ready` or
   `none`): its text has `Closes #<issue>` for a job from an issue, a link to the job's page (`[issues] public_url`),
   and the agent's own summary;
5. saves `<step>.md` (the agent's answer) and `diff.md` (the branch's whole change against its base, which the review
   and a later build read), and removes the workspace.

`READY` with no file changed is `BLOCKED`, with the reason on the history. A failure after the commit does not make the
commit again: the next try opens the workspace at the branch and goes on from the pull request. The GitHub App or token
needs Contents and Pull requests: read and write (Workflows: write to change `.github/workflows/`). The sandbox is
reached at `[sandbox] url` with `MFACTORY_SANDBOX_TOKEN`; without that token such a step waits.

A step with `manual: true` in the pipe is not claimed by a worker at all: the job waits there for a person, as at a human
step, and the Jobs page answers it with the step's outcomes.

## Checks

A `checks` step has no agent either (`checks_step.py`, [ADR 0049](../../docs/adr/0049-checks-run-on-their-own.md)). It
looks at the job's `head_sha`:

```yaml
gate:
  type: checks
  ci: wait                          # the repository's CI on the commit must pass. `ignore`, or no key: it is not read
  commands: ["npm ci", "npm test"]  # then these run in the sandbox, until one fails
  timeout_minutes: 30               # how long to wait for CI. 60 when not given
  on: { PASS: review, FAIL: { to: build, max: 2 } }
```

- While CI runs, the worker gives the job back with the note `waiting for CI: 3 of 5 done`, and looks again in 30
  seconds. When all of it has ended and a check failed, the step is `FAIL` and the commands do not run.
- `<step>.md` names the commit, each check with its link, and the command that failed with the end of its output. The
  end of the log of a failed GitHub Actions check is there too, when the token has Actions: read.
- One command may run for `[sandbox] command_timeout_seconds`. One that runs out of time has failed.
- The job is given to a person, at the same step, when nothing can tell: no check appeared in 5 minutes and there are no
  commands, CI did not end in time, a check was cancelled or needs an approval, or no build has made a commit.
- The step waits, and is tried again every 5 minutes, while the token may not read checks (Checks: read and Commit
  statuses: read) or there is no sandbox for the commands.

A step with neither `ci: wait` nor `commands` is a person's, as one with `manual: true` is.

## Workspaces

`mfactory_worker.workspace.Workspace` is a repository at one commit inside the sandbox ([packages/sandbox](../sandbox/README.md)):
`Workspace.open(...)` downloads the commit's tarball from GitHub and uploads it, the agent's tools read, write and run
there, and `commit(branch, message)` turns what changed into a commit through GitHub's Git Data API. The worker has no git
and no checkout, so nothing in a repository ever runs here. The worker's loop uses workspaces for the agents that have
one and for the commands of a `checks` step (above); the merge and verify steps come later ([ADR 0005](../../docs/adr/0005-executors.md)).
