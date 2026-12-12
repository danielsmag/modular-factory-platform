# 0001: Jobs run on a small engine in core, kept in PostgreSQL; a worker runs deployed agents

- Status: accepted, 2026-12-12
- Decides: D9 in `docs/components-plan.md`. Supersedes D7 for deployed agents. Applies D4. Keeps D1.
- Plan: [docs/jobs-plan.md](../jobs-plan.md)

## Context

The platform loads pipes and stores deployed agents, but nothing runs a pipe. D9 recommended porting
modular-factory's engine as it is. Two things changed since then:

- That engine is about 2,200 lines (`engine.py` and three mixins), and most of it is git worktrees,
  `gh`, issue trackers, job files on local disk with `fcntl` locks, and the host tool's loop. It never
  ran an agent: Claude Code ran it and called `mfactory done`. Its 586 engine tests need a fake `gh` on
  `PATH` and a bare git remote.
- The platform now runs from compose with PostgreSQL (D5, D3), and keeps deployed agents there.

What is worth keeping from the old engine is its routing rules, which are small and settled.

## Decision

1. **A new small engine** in `mfactory_core.jobs.engine`: plain functions that take a job, its pipe and
   an outcome and return the moved job. It does no IO. It keeps the old rules and nothing else:
   - a switched-off step is passed by its `skip` edge, and passing never counts toward `max`;
   - `max` on an edge is "this many times in a row"; once used up, the job goes to `escalate_to`;
   - any outcome at `escalate_to` clears the counts;
   - `done`, `rejected` and `failed` finish the job;
   - a person who merged by hand reports `MERGED` at a human step, and the job continues from the merge
     step's `MERGED` edge.
2. **Job state lives in PostgreSQL only** (`mfactory_jobs`, `mfactory_job_files`, migration 0003). No
   process holds a job in memory. A job keeps the pipe declaration and digest it started with, so
   editing a pipe never changes a running job. Every save names the version it read and fails if
   another save came first, so two writers can never both move one job.
3. **The API creates jobs by hand** (`POST /api/v1/jobs`) and takes outcomes
   (`POST /api/v1/jobs/{id}/outcome`), for human steps and for any step nothing else runs.
4. **A worker service, `mfactory-worker`**, claims running jobs at agent and review steps with
   `FOR UPDATE SKIP LOCKED` (D4), runs the step's deployed agent once with LangGraph, and moves the job
   with the engine. This supersedes D7 for deployed agents. Steps that need a checkout (`build`,
   `checks`, `merge`, `verify`) have no executor yet: they wait for an outcome reported by hand.
5. **LangGraph stays inside one agent run** (D1). It returns the agent's text and its `OUTCOME:`; the
   engine decides the next step. LangGraph never holds a job's state, and there is no checkpointer.
6. **`who` is shown, not enforced.** There is no login yet; `by` is recorded as given. It is enforced
   when roles arrive (C5).

## Consequences

- One set of routing rules, in about 120 lines, that the API and the worker share.
- The old characterization tests are not copied. The engine's behaviour is pinned by a test that walks
  the built-in pipe (`tests/test_jobs.py`).
- Nothing in core calls git or `gh`. When a step needs a checkout, an executor brings it, not the
  engine.
- The image gains LangGraph (`mfactory-agents[run]`) for the worker.
- GitHub issues as a job source, per-project job numbers and cost tracking are left for later.

## Alternatives

- **Port `engine.py` as it is** (D9's recommendation). It would bring the worktree, `gh` and tracker
  code and local job files the platform does not use, behind a large test harness.
- **LangGraph as the job engine.** A job's step would become graph state with a checkpointer: a second
  source of truth next to the pipes (D1).
- **Temporal, DBOS or Hatchet.** No measured need yet; a PostgreSQL queue is enough (D4).
