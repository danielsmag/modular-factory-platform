# 0007: A bundle binds projects, pipes and connections in one folder of the home

- Status: accepted, 2026-12-21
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
- The pipes and the connections are built in later steps; the first one only reads bundles and their projects.
- Moving a project between bundles changes the connections its next run uses, not the runs already finished.
