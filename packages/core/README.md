# core

The domain library: pipes, the engine, contracts and rules, python steps, job state and claims.
Every other package calls core; none holds rules of its own.

Plan items: A0 pipes folder, A1 contracts and rules, A2 python steps, A3 shared state and handoff.

Status: started. It holds `Settings`, what the dashboard reads (`Projects`, `Queue`,
the `DashboardSource` protocol and `EmptyDashboardSource`), pipes, jobs (the engine and the job store),
and the platform database schema (`mfactory_core.db`, Alembic).

## Pipes

`mfactory_core.pipes` reads a project's `factory/pipes/` folder, as Airflow reads its DAG folder. Every
`*.yaml`, `*.yml` and `*.py` file directly in it is a pipe file; a name starting with `_` or `.` is skipped,
so helpers can sit next to the pipes.

```python
# factory/pipes/services.py
from mfactory.sdk import Pipe, override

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

An agent step may say what its agent is given ([ADR 0028](../../docs/adr/0028-step-reads.md)):

```yaml
approve:
  type: agent
  reads: [request, spec.md, review.md]   # not given: everything
  on:
    APPROVE: ready-to-merge
    ESCALATE: escalated
```

`request` is the job's own text, and its parent's for a sub job; the other names are files of earlier steps, or
`diff.md`, `sub-jobs.md`, `waiting.md`, or a file a `jobs` step `shows` its sub jobs. `[]` gives only what the pipe
adds for the step. Another name is a pipe problem. It limits what the platform passes, not what an earlier agent copied
into its own file.

## Jobs

A job is one run of a pipe (`mfactory_core.jobs`, [docs/jobs-plan.md](../../docs/jobs-plan.md)).

- `engine.py` decides where a job goes: `start`, `move` (an outcome), `escalate`, and `outcomes` (what
  the step takes now). Plain functions with no IO, so the API and the worker follow the same rules: a
  switched-off step is passed by its `skip` edge, `max` counts an outcome taken in a row and then sends
  the job to `escalate_to`, and `done`, `rejected` and `failed` finish it. `hand_over` leaves the job at
  its step for a person to end, when a worker cannot tell how it ends.
- `store.py` keeps jobs in PostgreSQL (`mfactory_jobs`, `mfactory_job_files`), the only record of a job.
  A save names the version it read, so two writers never both move a job.
- `trace.py` keeps what each agent did (`mfactory_job_runs`, `mfactory_job_events`): a run per try of a step, and its
  events, which are changed in place while they are live. Every write moves the event's `rev` and sends a `NOTIFY`.
- `questions.py` keeps what people ask an agent about a run, and its answers (`mfactory_job_questions`): at most 50 a
  job, and one open question a conversation. `JobService.ask` checks and keeps one, and a worker answers it.
- `actions.py` (`JobActions`) is every change a person may make to a job, for the page's routes, the MCP tools and the
  planner: it checks who may and logs the change. `need` says what a job needs of one person, for the home page's alerts. `activity.py` keeps that log (`mfactory_job_activity`). The worker and the
  scheduler act for nobody and call `JobService`.
- `JobService.stop` ends a job as `rejected` at any step ([ADR 0035](../../docs/adr/0035-people-stop-jobs.md)).
- A job has a `priority` (`urgent`, `high`, `normal`, `low`): `JobStore.claim` gives a worker the most urgent job first,
  and a sub job starts with its parent's ([ADR 0043](../../docs/adr/0043-job-priority.md)).
- A job has an `effort` (`default`, `low`, `medium`, `high`), set and inherited as the priority is. The worker gives it to
  the job's agents ([ADR 0046](../../docs/adr/0046-job-effort.md)).
- `budgets.py` (`Budgets`) sums what a project and the organization spent this month, says when no run may start
  (`problem`), what the month will cost, and who may set a cap. Each value set is a row of `mfactory_budgets`
  ([ADR 0045](../../docs/adr/0045-monthly-budgets.md)).
- A job keeps the pipe declaration it started with; `pipes.resolve.pipeline_from_declaration` builds it
  again.
- `inputs.input_text` is what an agent at a step is given: the job's text and the earlier steps' files. A job
  from a GitHub issue has its title and text inside a fence, marked as the request from GitHub: it is data.
- `sub_jobs.py`: a job may open others (`JobService.open_sub_job`, one level), and waits until all are `done`. The store
  then writes how each ended in the parent's `sub-jobs.md`. `input_text` gives a sub job its parent's request, fenced
  as in the parent ([ADR 0022](../../docs/adr/0022-sub-jobs.md)).
- A `jobs` step opens them from the pipe, and ends with `PASS` when all are `done`, else `FAIL`:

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

  `team` is a team's id. `pipe` names one of the project's pipes; without it a person answers the sub job once.
- With `choose`, an agent's step before it picks which entries are opened (`picks.py`,
  [ADR 0023](../../docs/adr/0023-agents-pick-sub-jobs.md)):

  ```yaml
  pick-teams:
    type: agent
    on: { DONE: approvals }
  approvals:
    type: jobs
    choose: pick-teams
    open:
      - { title: Security review, team: ciso, always: true }
      - { title: DevOps review, team: devops, when: "servers, networks or deploys change" }
    on:
      PASS: build
      FAIL: escalated
  ```

  The agent names an entry by its `team`, or by its `name` where it has one. Without a pick that can be read, all are
  opened.
- `proposals.py`: with nothing in the pipe, the agent whose step leads to a maintainer's approval (`spec`) may propose
  sub jobs for other followed projects and for teams. They open with the approval, in the project they are for, assigned
  to the team that owns it. `JobService.run_pipe` lets agents do one instead of a person
  ([ADR 0024](../../docs/adr/0024-agents-propose-sub-jobs.md)).
- A job is named by its key, `MF-57`, made from its id and unique across the platform
  ([ADR 0029](../../docs/adr/0029-job-keys.md)). When it came from an issue, it has an `issue` (number, link,
  author). An issue gives one job, ever: `JobStore.create` returns None for a second
  ([ADR 0002](../../docs/adr/0002-issue-jobs.md)).
- `comments.py` writes what a job tells its issue: when a move leaves a job from an issue at a human step, or ends it,
  `PostgresJobStore.save` writes a row in `mfactory_job_outbox` in the same transaction, and the scheduler writes the
  comment on GitHub ([ADR 0003](../../docs/adr/0003-issue-comments.md)). The scheduler also reads the author's reply on
  the issue as the answer to a step with `who: author`; `input_text` puts an answer written on GitHub or Jira inside a fence, as
  data ([ADR 0004](../../docs/adr/0004-issue-answers.md)).

## People and access

`users/` holds the organization's users, teams and job desks, and who may do what: `People`, `Desks` and `Access`.
`audit.py` (`AuditLog`) keeps who changed them, and who changed a connection, in `mfactory_audit`
([ADR 0047](../../docs/adr/0047-audit-log.md)). Each method that writes records what it changed, right after it. A new
one has to do so too. Never give it a secret.

## The planner

People ask the planner about what the platform has ([ADR 0036](../../docs/adr/0036-the-planner.md)).

- `reads.py` (`FactoryReads`) is what one person reads of the platform: projects, pipes, jobs, runs, desks, connections
  and policies, each only as far as they may see it. The MCP tools and the planner both answer with it. A method's
  docstring is the description a model reads.
- `planner/messages.py` keeps the messages and answers (`mfactory_planner_messages`), with one open message a
  conversation. `PlannerService` is what the page's routes and the MCP tools call: a conversation is only its owner's,
  and goes on only where it began. A message's `source` decides which tools the planner gets for it.
- `planner.asker` says who the planner answers as, and refuses a message with no active user behind it.
- `planner/tools.py` (`PlannerTools`) is what the planner may call for one message: the reads, and the changes of
  `JobActions` as the person who asks, at most 5 ([ADR 0037](../../docs/adr/0037-the-planner-changes-jobs.md)). What a
  tool gives is fenced as data, and what it refuses is told. `TOOLS` names them all, for the policies. `set_budget` and
  `remove_budget` change a budget, for an admin.
- `planner/scans.py` (`Scans`) says when the planner compares the open jobs, and what it is given
  ([ADR 0038](../../docs/adr/0038-the-planner-compares-open-jobs.md)). `ScanTools` in `tools.py` is all it may call then.
- `planner/findings.py` (`Findings`) keeps what it found (`mfactory_planner_findings`), shows a person those whose two
  jobs they see, and carries out what they decide through `JobActions`.
- `planner/tasks.py` (`Tasks`) keeps the questions people have answered each hour, day or week
  (`mfactory_planner_tasks`), and asks those that are due
  ([ADR 0039](../../docs/adr/0039-scheduled-questions-to-the-planner.md)). `Schedule` says when that is in the owner's
  time zone. The planner only reads for them: `PlannerTools.reading`.

## Home repository and projects

The home repository is where a user manages the platform, as `AIRFLOW_HOME` is for Airflow. It holds
`platform.toml` (`mfactory_core.home`: `[server]`, `[github]`, `[refresh]`, `[issues]`, `[jira]`, `[connections]`) and `projects/`, the GitHub
repositories the platform follows. Commands find it by `MFACTORY_HOME`, else the nearest folder upward
with `platform.toml`. No secret goes in it: it is meant for git.

`mfactory_core.projects` reads `projects/` as pipes are read: every `*.yaml`, `*.yml` and `*.py`, a
name starting with `_` skipped, a broken file reported while the others load. A subscription has a
`repo` (`owner/name`; the owner is its org), and optional `description`, `branch`, `tags`, `teams`
(`org/team-slug`) and `owners` (GitHub usernames), `connections` (a connection id by role, `github` or a model
provider, in place of `github_default` or `<provider>_default`), and `issues`: `false` to take no issues from the repository,
or `{label: name}` for another label than `[issues] label`. Jira needs nothing here: a labelled ticket of any Jira
project finds its project ([ADR 0013](../../docs/adr/0013-jira-any-project.md)). The optional settings are the platform's, in
`platform.toml`:

```toml
[jira]
label = "factory"                         # default: [issues] label
sprint = "open"                           # only tickets in an open sprint (Scrum)
statuses = ["Selected for Development"]   # only tickets in these statuses (Kanban)

[jira.move]                               # a step of the pipe, or done, rejected or failed -> the ticket's Jira status
build = "In Development"
review = "Code Review"
done = "Done"
```

Name in `[jira.move]` only the steps you want: at any other the ticket stays where it is, so a board with 14 columns may
need five of them ([ADR 0012](../../docs/adr/0012-jira-moves.md)).

In Python:

```python
from mfactory.sdk import Project

for name in ("web", "admin"):
    Project(f"acme/{name}", tags=["frontend"], teams=["acme/web"], owners=["noa"])
```

Python files run like Python pipe files (`mfactory_core.python_files`): their own process, no
environment (so never a token), a time limit, cached by content. A name, or a repository, declared
twice is a problem naming both files.

### Reading the followed repositories

`mfactory_core.github` reads GitHub's REST API with the standard library. The token comes from
the `github_default` connection (a token, or a GitHub App's installation token for the repository's owner),
else `MFACTORY_GITHUB_TOKEN`, else `GITHUB_TOKEN`, else `gh auth token`; without one only public
repositories can be read, at 60 requests an hour. `mfactory_core.mirror` keeps each repository's
`factory/` folder in the home's `.cache/repos/<owner>/<name>/<commit>/`, asks GitHub for the branch's
tip at most once per `[refresh] seconds`, and downloads again only when the commit changed.
`mfactory_core.home_source.HomeDashboardSource` turns each subscription into a dashboard row: the
project's pipes and settings, plus its repository, org, tags, teams and owners. A followed project's
settings come from its files only, never from the server's environment.

## Settings

`mfactory_core.config` reads `factory/factory.toml`. Each layer overrides the one before, setting by
setting: the defaults (declared on `FactorySettings`), `factory/factory.toml` (committed),
`factory/factory.local.toml` (personal, git-ignored), then environment variables
`MFACTORY_<SECTION>_<KEY>`. `LoadedSettings.sources` says where each value came from. A new setting is a
field on a section dataclass, with its default and help text; the starter file and the checks follow
from it.

A project needs only `factory/factory.toml` (it may hold just `schema = 1`) and its pipes folder,
`factory/pipes/`. `render_settings_template()` gives a `factory.toml` that lists every setting.

`mfactory-init` (`mfactory_core.init`), the compose file's init service, writes a home's missing
starter files (`home_starter/` mirrors the home's layout), the skills for a coding tool (`skills/`, `skill_kit.py`) when the
home is new, and brings the database to the latest schema. A fenced block in a skill whose first line is `# <path>` is a
file, and a test loads it with the platform's own loaders.

Core uses the standard library plus PyYAML (and SQLAlchemy, Alembic and psycopg for the database), so
any package can import it. Its types are plain frozen
dataclasses; FastAPI serializes them as they are.

A member of the uv workspace: `uv sync --all-packages` at the repository root installs it.
