# 0022: Sub jobs

- Status: accepted, 2026-12-27
- Extends [0019](0019-job-desks.md), [0020](0020-job-assignees.md) and [0021](0021-jobs-wait.md).

## Context

One issue makes one job, but the work may need more than one team, such as DevOps and security. A job could wait for
one other job at a time, nothing linked the two, and what the other team wrote did not reach the job that waited.

## Decision

1. An open job may open sub jobs: normal jobs of the same project, each with a number, a pipe and an assignee, and a
   link to the parent. Whoever sees a job may open one for it. They have no issue: only the parent comments on it.
2. One level: a sub job opens none.
3. The parent waits for all of them (`waiting_for` is `jobs:`) and goes on by itself when the last is `done`. If one is
   rejected or failed it stays paused until someone says to go on, as in 0021. A job that waits for something else
   opens no sub job until it goes on.
4. With no pipe named, a sub job runs `one-answer`: one human step, `DONE` or `REJECT`, with no agent.
5. When the wait ends, the parent gets `sub-jobs.md`: how every sub job ended, and the last text of each.
6. A sub job shows its parent's request on its page and gives it to its agents, fenced as in the parent. The request is
   never copied into the sub job's own text, which is not fenced.
7. A step of the type `jobs` opens the sub jobs listed under `open`, each with a `title` and optionally `text`, `team`,
   `pipe` and `shows` (a file of the parent to give it, fenced for agents). A worker does it, with no agent. It ends
   with `PASS` when all are `done`, and with `FAIL` when all have ended and one was not: the pipe says what that means,
   so here the parent does not stay paused. A step visited again opens a new set.
8. While a `jobs` step waits, "Continue" is refused, because anyone who sees the job may press it. Who may answer the
   step can end it early with `PASS` or `FAIL`, and the history says who did.
9. A pipe with only human steps does not take `MERGED`: it makes nothing to merge.

## Consequences

- A team given a sub job reads the parent's title and text, though it does not see the parent.
- Who sees only the parent reads the titles, states and results of its sub jobs, but cannot open them.
- A maintainer of the project may answer a sub job given to another team, and anyone who sees it may assign it
  elsewhere: the history says who answered, and nothing makes it be that team.
- A `jobs` step whose team or pipe is not there parks the job with a note, as a missing agent does. A pipe that names a
  missing pipe, or one that opens jobs itself, does not load.
- A parent that ends early, or whose `jobs` step is ended early, leaves its open sub jobs running: there is no way to cancel a job.

## Alternatives

- **Several jobs from one issue.** It breaks "one issue, one job", and each would comment on the issue.
- **Let agents open sub jobs.** An issue's text is untrusted, and each job can spend model tokens.
  [0023](0023-agents-pick-sub-jobs.md) lets one pick from a list.
