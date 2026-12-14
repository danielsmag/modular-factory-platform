# worker

`mfactory-worker`, the compose file's worker service. It runs the agents of a job's steps; the API and the
engine in `mfactory_core.jobs` do everything else ([docs/jobs-plan.md](../../docs/jobs-plan.md)).

A job in PostgreSQL is waiting at a step. The worker:

1. **claims** the oldest running job at an `agent` or `review` step (`FOR UPDATE SKIP LOCKED`, so two workers never
   take the same one). The claim is a lease it renews while it works;
2. finds the step's agent: the **latest deployment** of the agent named after the step (a `review` step runs
   `reviewer`), else the default agent of that name. A draft in the home is never used;
3. runs it once with LangGraph, giving it the job's text and what the earlier steps wrote;
4. saves its answer as `<step>.md`, and moves the job with the engine on the `OUTCOME:` the answer ends with.

LangGraph works inside that one run. It never sees the pipe, and the job's step is not LangGraph state.

A step it cannot run **waits instead of failing**, with the reason in the job's `note`, and is looked at again after
5 minutes, so a later deploy is picked up: no agent has that name, or the worker has no model key
(`ANTHROPIC_API_KEY`). A run that fails (a model error, no `OUTCOME:` line, an outcome the step does not take) is
retried after 30 s, then 60 s; the third failure sends the job to `escalate_to` with the error as the reason. A worker
that dies leaves its job after the lease (2 minutes) and the next claim retries it.

If a person moves the job while the agent runs, the worker's save fails the version check and its result is dropped.

One job at a time per process. For more, `docker compose up -d --scale mfactory-worker=2`.

It needs `MFACTORY_DATABASE_URL`, and `ANTHROPIC_API_KEY` for the default agents. It is in the platform image, where
LangGraph is installed; nothing else there imports it.

## Workspaces

`mfactory_worker.workspace.Workspace` is a repository at one commit inside the sandbox ([packages/sandbox](../sandbox/README.md)):
`Workspace.open(...)` downloads the commit's tarball from GitHub and uploads it, the agent's tools read, write and run
there, and `commit(branch, message)` turns what changed into a commit through GitHub's Git Data API. The worker has no git
and no checkout, so nothing in a repository ever runs here. The worker's loop does not use workspaces yet: the executors
that do come in later steps ([ADR 0005](../../docs/adr/0005-executors.md)).
