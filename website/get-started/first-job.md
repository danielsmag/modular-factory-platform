# First job

A job is one run of a pipe. After [install](/get-started/install), the page is at `http://127.0.0.1:4747`.

## Before a job can run

1. Sign in as `admin`. The password is `MFACTORY_ADMIN_PASSWORD` in `.env`.
2. Replace the example in `projects/example.yaml` with a repository you follow. See [Projects](/concepts/projects).
3. Add a model key: `ANTHROPIC_API_KEY` in `.env`, or an `anthropic_default` / `openai_default` connection in Settings. Without it a job waits at its agent step, with the reason on the job.
4. For `build`, add `github_default` with Contents: read and write and Pull requests: read and write. For the checks after it, also Checks: read and Commit statuses: read. See [Connections](/concepts/connections).

Restart after changing `.env`:

```bash
docker compose up -d
```

## Start a job on the page

Open **Jobs**, choose **New job**, pick the project, give a title and text. The job starts on the project's default pipe unless you name another.

The default pipe is intake, spec, a person approves the spec, build, checks, review, approve, and a person merges. A job keeps the pipe it started with, so a later change to the pipe applies to jobs made after it.

A job is named by its key, `MF-57`, unique across the platform.

## Start a job from an issue

Label an open GitHub issue `factory`. The scheduler turns it into a job on the project's default pipe. See [GitHub and Jira](/guides/github-and-jira).

## What you see

- **Job desk** — jobs that need a person
- **Jobs** — the list, and one job's steps, files and live trace
- A human step waits until someone answers it on the page, or the issue author replies when the step is `who: author`

The checks wait for the repository's CI on the pull request. A repository without CI needs `commands` in its pipe, or a person answers the step: see [Pipes](/concepts/pipes).

`merge` and `verify` steps, which no worker runs yet, wait for a person. The Jobs page answers them with the step's outcomes.

## Next

- [Jobs](/concepts/jobs)
- [Web UI](/guides/web-ui)
