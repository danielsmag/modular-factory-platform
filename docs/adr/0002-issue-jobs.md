# 0002: A scheduler service turns labelled GitHub issues into numbered jobs

- Status: accepted, 2026-12-14
- Decides: how a GitHub issue becomes a job, and how jobs are numbered. Builds on [0001](0001-jobs-engine.md).

## Context

Jobs are made by hand today (`POST /api/v1/jobs`, the New job form, an MCP tool). The platform already follows
GitHub repositories, but it does not read their issues. A team that tracks its work in issues has to copy each
one into the platform. The platform also numbers jobs globally (`#412`), which says nothing to someone who works
on one project.

## Decision

1. **Which issues:** an open issue with a label becomes a job. The label is `factory` unless `platform.toml`
   (`[issues] label`) or the project (`issues: {label: "..."}` in `projects/`) says otherwise, and
   `issues: false` takes no issues from a repository.
2. **Who polls:** a new compose service, `mfactory-scheduler`, in the image, polling every `[refresh] seconds`.
   There is one working copy, as Airflow's scheduler: it holds a PostgreSQL advisory lock, and a second copy waits
   for it. Polling, not webhooks, because the platform runs behind `127.0.0.1` and nothing outside can call it.
3. **The scheduler only reads GitHub and calls `JobService`.** It never routes a job itself: a job is made by
   `JobService.create_from_issue`, so the engine's rules apply as they do to a job made by hand.
4. **One issue, one job, ever.** A unique index on `(project, issue_number)` means a second poll, a second
   scheduler, or a label taken off and put on again never makes another job. The check and the insert are one
   transaction with the number, so a refused job does not use a number up.
5. **Job numbers** (no longer shown: [0029](0029-job-keys.md) names a job by its key): every job has a number within its project (`hello-world #3`), from a counter per project
   (`mfactory_job_numbers`) that is never reused. The global `id` stays what the API's routes and the page's
   addresses use. The issue's number is kept separately, with its link and its author, as the job's `issue`.
6. **Issue text is untrusted data.** Anyone who can open an issue can write it. `input_text` puts the title and
   the body inside a code fence marked as the request from GitHub, longer than any run of backticks in the text,
   so an issue cannot pose as instructions to an agent. The text is copied when the job is made; later edits to
   the issue do not change it.
7. **Sign-in:** the scheduler reads GitHub with the `github_default` connection, a token or a GitHub App's
   installation token, resolved by the same helper the API uses.

## Consequences

- A new service to run, with one working copy. It has no health check, like the worker.
- A poll of a list that has not changed costs no rate limit: GitHub answers `304` to the list's ETag.
- A label taken off an issue does not stop or remove its job. A job made from an issue that was closed
  afterwards keeps running.
- Writing back to the issue (comments, taking the author's reply as an answer) is not in this decision; it comes
  with its own.

## Alternatives

- **Webhooks.** Instant, but they need a public address and a signature check. The GitHub App can take them later
  without being made again.
- **Poll in the API process.** No new service, but then several API copies would each poll, and a slow GitHub would
  sit in the web server's process.
- **Number jobs by `id` with a per-project filter in the page.** The numbers would skip, and deleting a job would
  change what a number means. A counter per project does not.
- **Key the unique index on the issue's URL.** Works until a repository is renamed.
