# 0016: Whose issues become jobs, and who is told

- Status: accepted, 2026-12-25
- Decides: which authors' issues and tickets become jobs, and who a question notifies. Extends
  [0015](0015-people-on-trackers.md).

## Context

Any labelled issue became a job, and a question on an issue notified only those already watching it.

## Decision

1. `[issues] authors` is `anyone` (default), `users` or `team`. It takes `[auth] login`.
2. Another author's issue gets one comment and no job. A `/mfactory` reply after it, by an admin of the project's team
   or of the organization, makes the job. So does linking the account.
3. Nothing about this is stored: the issue's comments say what was asked.
4. A question for a maintainer mentions the members of the project's team who linked an account, ten at most. The
   names come from the database; mentions in an agent's text stay inert.

## Consequences

- Each waiting outsider's issue costs one reading of its comments on every tick.
- A project with no team mentions nobody, and only an organization admin can start an outsider's issue there.
