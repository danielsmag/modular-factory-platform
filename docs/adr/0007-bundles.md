# 0007: A bundle binds projects, pipes and connections in one folder of the home

- Status: superseded by [0018](0018-no-bundles.md), 2026-12-26
- Builds on the home repository's `projects/` and on connections.

## Context

Projects are subscriptions in `projects/`, pipes live in each repository's `factory/pipes/`, and connections are
global: the platform looks up fixed ids (`github_default`, `<provider>_default`), so every project uses the same GitHub
App and model key. Nothing says "these projects run these pipes with these connections", and a pipe cannot be shared
between repositories.

## Decision

1. **A bundle is a folder in the home**: `bundles/<name>/bundle.yaml`, and later `bundles/<name>/pipes/`. It is for
   binding. It is not an installable package and has no version.
2. **The bundle file declares its projects**, with the fields of a file in `projects/`. A project is a repository, a
   bundle has several, and a project is in at most one bundle. A name or a repository declared twice, in two
   bundles or in a bundle and `projects/`, is a problem that names both files. `projects/` keeps working for projects
   in no bundle.
3. **Connections are named by role, as ids only** (`github: github_acme`). A role with no entry falls back to today's
   id. A role that names a connection that does not exist is refused, never replaced by the default.
4. **Pipes are found in order**: built-in, then the bundle's, then the repository's, so the repository's pipe of a name
   wins. The default pipe is the one the job names, else the repository's `[pipes] default`, else the bundle's
   `default_pipe`, else `default`.
5. **Nothing about the bundle is stored on a job.** A job keeps its merged pipe, connections are looked up at each run,
   and the bundle is found from the job's project each time.
6. A folder whose name starts with `_` or `.` is skipped, and `bundle.yaml` is YAML only.

## Consequences

- Several GitHub Apps and model keys can serve different sets of repositories.
- A pipe is shared by putting it in `bundles/<name>/pipes/`; a repository's pipe of the same name still wins, and
  `extends: bundle:<name>` builds on the bundle's. A bundle's pipe problems are reported once, on the bundle.
- A repository in a bundle is read, committed to and opened pull requests with the bundle's `github` connection, and a
  model runs on the bundle's key for its provider unless the agent names one. The order for a model is the agent's `key:`,
  the bundle's, `<provider>_default`, then the environment.
- The `jira` role is not built: the Trackers page still reads `jira_default` for every project.
- Moving a project between bundles changes the connections its next run uses, not the runs already finished.
