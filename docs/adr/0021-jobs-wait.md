# 0021: A job held by a team, and a job that waits

- Status: accepted, 2026-12-27
- Extends [0019](0019-job-desks.md) and [0020](0020-job-assignees.md), and replaces 0020's "an assignee gets no new
  right".

## Context

A job can be assigned to one user. Work often belongs to a team, and a person who is blocked until another team does
its part had no way to say so: the job looked like it was moving, and the other team did not find it.

## Decision

1. A job's assignee is a user or a team.
2. A job may also wait for a user or a team, with a reason. Its assignee stays. While it waits no worker claims it and
   no outcome is taken: on the page, over MCP, or by a reply on its issue. "Continue" ends the wait, and may leave a
   note that later steps read (`waiting.md`).
3. Who is assigned or waited for holds the job: they see it and answer its steps as a maintainer, though they do not
   see its project. They get that one job, and only while they hold it.
4. A job may wait for another job instead. It goes on by itself when that one is `done`, in the same transaction; if
   that one is rejected or failed it stays paused until someone says to go on. Who asks has to see both jobs, and a
   circle of jobs waiting for each other is refused. It gives nobody access, and works with sign-in off.
5. Anyone who sees a job may assign it, make it wait, or let it go on. Any team may be named; a user must see the
   project or be in a team the job is with.

## Consequences

- Whoever sees a job can open that one job to any team.
- A user assigned a job keeps seeing it after they stop seeing its project, until someone assigns it elsewhere.
- An agent already running when a job starts to wait finishes its step, and the result is kept. A pull request closed
  without merging still ends the job. A job that ends waits for nobody.
- Replies written on the issue while the job waits are read once it goes on. A holder who does not see the project
  answers on the page, not with `/mfactory`.
- Nobody is notified: a held job shows under "Assigned to me".
- Someone who does not see the job waited for is told only that it is another job, and how it stands.
