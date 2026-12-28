# 0028. A step says what its agent is given

Status: accepted, 2026-12-28.

## Context

Every agent was given the job's request and the newest file of every earlier step. An agent that only has to check the
spec against the review was also given the text anyone could write on the issue, and paid tokens for all of it.

## Decision

- An agent step of a pipe may list `reads`: `request` (the job's own text, and its parent's for a sub job) and file
  names, such as `spec.md`. The agent is given those, and what the pipe adds for the step.
- Without `reads` the agent is given everything, as before.
- A name no job could be given is a pipe problem when the pipe loads.
- A run of such a step notes in its trace what it was given.

## Consequences

- `reads` controls what the platform passes, not what an earlier agent copied: a step that reads `intake.md` reads
  whatever `intake` quoted from the issue in it.
- A workspace is not affected: an agent with one still sees the job's branch.
- It is written in the project's repository, so it is the project's choice. A policy in the home cannot yet demand it.
