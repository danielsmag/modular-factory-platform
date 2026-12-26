# 0020: Job assignees

- Status: accepted, 2026-12-26
- Extends [0019](0019-job-desks.md).

## Context

A desk shows everyone on it the same jobs. People want to say who takes a job, and to find theirs, on one desk or
on all of them.

## Decision

1. A job has at most one assignee, kept on the job by username. Assigning is not a move: it changes no version and
   takes no claim from a worker.
2. Anyone who sees a job may assign it, to any active user who sees its project, or to nobody.
3. The board filters a desk by assignee, and "Assigned to me" is the user's jobs from everything they see.
4. Who manages a desk adds and removes its users on the board, as well as in Settings.

Not changed: an assignee gets no right to see or answer that they did not have.

## Consequences

- A user who later stops seeing the project stays named as the assignee until someone changes it.
- The tracker's assignee and the job's are not synced, and nobody is notified.
