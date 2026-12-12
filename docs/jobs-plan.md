# Jobs: a small engine, a job store, a worker, and Jobs in the web page

## Context

The platform loads pipes and stores deployed agents, but nothing runs a pipe: there are no jobs, no job
state and no engine. This plan adds them in three PRs, pausing for review between them:

- **PR 1:** jobs, the engine, the job store and the API. Jobs are created and moved by hand.
- **PR 2:** the worker service, which runs a step's deployed agent.
- **PR 3:** Jobs in the web page, and job tools on the MCP server.

Decisions made by the user (2026-12-12), recorded in [ADR 0001](adr/0001-jobs-engine.md):

- **A new small engine** in `packages/core`, not a port of modular-factory's `engine.py`. It keeps only
  the old routing rules.
- **A worker service** (`mfactory-worker`, in compose) runs deployed agents with LangGraph.
- **Jobs are created by hand** (`POST /api/v1/jobs`). GitHub issues as a job source come later.

## How it works

```
            ┌──────────────────────── PostgreSQL ────────────────────────┐
            │  mfactory_jobs       one row per job: step, status, taken,  │
            │                      history, version, claimed_by …         │
            │  mfactory_job_files  each step's text: intake.md, …         │
            └───────────▲──────────────────────────────▲─────────────────┘
                        │ read / save                  │ claim / save
              ┌─────────┴─────────┐          ┌─────────┴──────────┐
 person ────► │   mfactory-api    │          │  mfactory-worker   │
 (curl, page, │ create a job      │          │ claims agent steps │
  MCP)        │ report an outcome │          │ runs the agent     │
              └─────────┬─────────┘          └───┬────────────┬───┘
                        │ calls                  │ calls      │ calls
                        ▼                        ▼            ▼
              ┌────────────────────────────────────┐   ┌──────────────┐
              │ engine (pure functions in core)    │   │  LangGraph   │
              │ start / move / escalate            │   │ (one agent,  │
              │ "given this job, pipe and outcome, │   │  one step)   │
              │  where does the job go next?"      │   └──────────────┘
              └────────────────────────────────────┘
```

- **Job state is in PostgreSQL only.** No process holds a job in memory, so the API and the worker can
  restart at any time.
- **The engine only decides.** It takes a job, its pipe and an outcome, and returns the moved job. It
  touches no database, model or network. The API and the worker both call it, so both follow the same
  rules.
- **No scheduler: the jobs table is the queue.** The API creates jobs and takes outcomes from people.
  The worker polls for jobs at steps it can run. A job's `status` says whose turn it is: `waiting` (a
  person, at a human step), `running` (the worker, or a person reporting by hand), or finished (`done`,
  `rejected`, `failed`).
- **LangGraph works inside one step.** The worker claims a job at `intake`, gives the deployed `intake`
  agent the job's text and earlier step files, and LangGraph runs the model and tool loop until the
  agent ends with `OUTCOME: ACCEPT`. The worker saves the answer as `intake.md`, and
  `engine.move(job, pipe, "ACCEPT")` says the next step is `spec`. LangGraph never sees the pipe, and
  there is no checkpointer (D1).
- **Two writers never both move a job.** The worker claims with `FOR UPDATE SKIP LOCKED` and a lease it
  renews while the agent runs. Every move bumps the job's `version`, and a save fails if the version
  changed since it was read: a person who answers from the page while the worker is running wins, and
  the worker drops its result.

## Engine rules (kept from modular-factory, nothing else)

- A switched-off step is passed by its `skip` edge, recorded in the history as skipped. Passing never
  counts toward `max`.
- `max` on an edge is "this many times in a row", counted in `taken["step.OUTCOME"]`. Taking an outcome
  clears the counts of the step's other outcomes. When the count has already reached `max`, the job
  goes to `escalate_to`, with the reason `max 2 reached for intake.NEEDS-INFO`.
- Any outcome at the `escalate_to` step clears `taken`.
- `done`, `rejected` and `failed` finish the job.
- An outcome must be one the step takes; otherwise the error lists them.
- A person who merged by hand reports `MERGED` at a human step. The job continues from the merge step's
  `MERGED` edge, as the old engine did when it found a pull request merged on GitHub.
- `who` is shown, not enforced: there is no login yet. `by` is recorded as given.
- A job keeps the pipe declaration and digest it started with.

## PR 1: jobs, the engine, the job store and the API

| File | What |
| --- | --- |
| `docs/adr/0001-jobs-engine.md`, `docs/adr/README.md` | the decision: D9, D7, D4, D1 |
| `docs/components-plan.md` | D9, D7, D4 marked decided; §7 and §10 brought up to date |
| `packages/core/src/mfactory_core/jobs/model.py` | `Job`, `HistoryEntry`, `JobFile`, the errors |
| `.../jobs/engine.py` | `start`, `move`, `escalate`, `outcomes` |
| `.../jobs/inputs.py` | `input_text(job, files)`: what an agent at a step is given |
| `.../jobs/store.py` | `JobStore`, `PostgresJobStore`, `JobStoreState` (the agents store's pattern) |
| `.../db/migrations/versions/0003_create_mfactory_jobs.py` | `mfactory_jobs` (with the worker's claim columns), `mfactory_job_files` |
| `.../pipes/resolve.py` | `pipeline_from_declaration`: a job's pinned pipe back |
| `.../dashboard.py`, `repo_source.py`, `home_source.py` | `DashboardSource.pipeline(project, name)`: the pipe a new job runs |
| `packages/api/src/mfactory_api/routes/jobs.py`, `container.py` | the routes below |

Routes (writes need `X-Requested-By: mfactory`; 503 without a database):

- `POST /api/v1/jobs` `{project, pipe?, title, text}`: a job on the project's pipe as it is now.
- `GET /api/v1/jobs?project=&status=&limit=`, `GET /api/v1/jobs/{id}`: the job, its history, its
  files, and what its step takes now (`outcomes`, `who`, `ask`, `shows`).
- `GET /api/v1/jobs/{id}/files/{name}`: the newest file of that name.
- `POST /api/v1/jobs/{id}/outcome` `{step, outcome, text?, by?}`: answers a human step, or reports any
  other step's outcome by hand. `step` must still be the job's step (409 otherwise). `text` is saved as
  `<step>.md` in the same transaction as the move.

Tests: `tests/test_jobs.py::test_a_job_walks_the_default_pipe` (the engine over the built-in pipe) and
`tests/test_api.py::test_jobs_are_created_and_moved_through_the_api` (an in-memory store).

## PR 2: the worker

- `agent_from_deployment(deployment, folder)` in `packages/agents`: a snapshot back into an `AgentSpec`,
  its files written to `folder` so `tools.py` can be imported, refused if the content hash differs.
- Which agent runs a step: an `agent` step runs the agent named after the step, a `review` step runs
  `reviewer`. The latest deployment of that name, else the built-in default. Drafts are never used.
- `JobStore.claim(worker, lease_seconds)`: one `UPDATE … WHERE id = (SELECT … FOR UPDATE SKIP LOCKED
  LIMIT 1)` over running jobs at `agent` or `review` steps whose `run_after` has come and whose claim has
  run out. It increments `attempts`. Plus `renew` and `park(note, run_after)`.
- `packages/worker` (`mfactory-worker`, Python 3.15, only in the image): claim, run, save, release; a
  2 s wait when there is nothing to do; a thread renews the lease while an agent runs; SIGTERM stops it
  after the current job. One job per process; `docker compose up --scale mfactory-worker=2` for more.
- A step that cannot run waits with a note instead of failing: no agent of that name, or no
  `ANTHROPIC_API_KEY`. It is tried again 5 minutes later, so a later deploy is picked up.
- An answer with no outcome, a model error, or a worker that died is retried after a back-off; the 3rd
  attempt escalates with the error as the reason.
- `Dockerfile` installs `mfactory-worker` (and with it LangGraph); `deploy/docker-compose.yaml` gains the
  `mfactory-worker` service and passes `ANTHROPIC_API_KEY` from `.env`.

Tests: `tests/test_worker.py::test_the_worker_runs_intake_then_parks_at_a_step_with_no_agent` (a fake
runner and in-memory stores) and `tests/test_jobs.py::test_two_claims_never_take_one_job` (real
PostgreSQL, skipped unless `MFACTORY_TEST_DATABASE_URL` is set).

## PR 3: Jobs in the web page, and MCP job tools

- The Jobs entry in the sidebar: a table of jobs refreshed every 5 s, a New job form, and a job page with
  the pipe graph and its current step, the history, the files (`shows` first), the request, and one
  button per outcome with a text box and a name. The page sends the step it showed, so an answer made
  after someone else's is refused and shown as "moved on", and the page reloads. A refresh never
  redraws under a text box that has the cursor. The page and the routes share `JobService`
  (`mfactory_core.jobs.service`), which the MCP tools use too.
- MCP tools `list_jobs`, `job_status` (with the agent's input text and the outcomes), `read_job_file`,
  and `report_outcome`, the server's first write tool. It calls the same code as the route, so Claude
  Code can drive a job by hand as the old host loop did. It refuses a step that waits for a person:
  `who` is not enforced, so only the Jobs page, where a person is looking, answers those.

Test: `tests/test_mcp.py` lists a job, reports one outcome through the client, and is refused at a
human step.

## Not in these PRs

- Executors that need a checkout: `build`, `checks`, `merge`, `verify`. Those steps wait for an outcome
  reported by hand.
- GitHub issues as a job source; login, roles and enforcing `who`.
- An `agent:` key on a step, to run an agent with another name.
- Per-project job numbers, cost tracking, and the legacy `/queue.json` and project rows' `jobs`.

## Verification

- `make check` for every PR, and the `cli-wheel` CI job (core is bundled into the CLI's wheel).
- PR 1: `make image`, then compose with `MFACTORY_IMAGE=mfactory:dev`; create a job with curl on a
  followed project, move it to `rejected`, and read `/api/v1/jobs/{id}`.
- PR 2: with the worker running, a job on the default pipe parks at `spec` without a key; with a key,
  intake gets a real answer; deploying an agent named `spec` moves the parked job on; stopping the
  worker during a run lets the lease run out and the next claim retry.
- PR 3: `npm run typecheck`, `npm run build`, and the page in headless Chrome.
