# 0018: There are no bundles; a project names its connections

- Status: accepted, 2026-12-26
- Supersedes [0007](0007-bundles.md).

## Context

A bundle grouped projects in the home and gave them connections, pipes and a default pipe. It was a second place to
declare a project, beside `projects/`, and a second layer of pipes, beside the repository's and the built-in one. The
concept is dropped. The one thing only a bundle could do, and that a home needs, is give a project its own GitHub
connection or model key.

## Decision

1. A project is declared only in `projects/`.
2. A project may name `connections`, an id by role: `github`, or a model provider such as `anthropic`. A role with no
   entry uses `github_default` or `<provider>_default`. A named connection that does not exist is refused, never
   replaced by the default. An agent's `key:` still comes first.
3. Pipes are the built-in one and the repository's. There is no `extends: bundle:<name>` and no shared `default_pipe`.
4. A home that still has folders in `bundles/` shows a problem that says to move their projects to `projects/`.

## Consequences

- To upgrade a home with bundles, move each bundle's `projects` into a file in `projects/`, and copy its
  `connections` onto each of them.
- A pipe shared through a bundle has to be copied into each repository's `factory/pipes/`.
- The dashboard has no Bundles page and no filter over all pages. The Trackers page is back in the sidebar.
