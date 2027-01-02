# scheduler

`mfactory-scheduler`, the compose file's scheduler service. It turns open GitHub issues into jobs, comments on the issue
when its job needs a person or ends, and takes the author's reply as the answer; the API, the worker and the engine in
`mfactory_core.jobs` do everything else ([ADR 0002](../../docs/adr/0002-issue-jobs.md),
[ADR 0003](../../docs/adr/0003-issue-comments.md), [ADR 0004](../../docs/adr/0004-issue-answers.md)).

Every `[refresh] seconds` (60 by default) it:

1. **holds a PostgreSQL advisory lock.** There is one working copy, as Airflow's scheduler is run: a second copy
   waits, and takes over when the first stops or loses its database connection;
2. **loads the home's projects** (`projects/`), so a project added there is followed at once;
3. **lists each project's open issues with its label**: `factory`, unless `[issues] label` in `platform.toml` or the
   project's own `issues: {label: ...}` says otherwise. A project with `issues: false` is not asked. Pull requests are
   left out. The list is asked with its ETag, so a list that has not changed costs no rate limit. With a
   `jira_default` connection it also lists the labelled tickets of every Jira project
   ([ADR 0013](../../docs/adr/0013-jira-any-project.md)). A ticket goes to the project its label `project:<name>` names, or
   to the only one there is; else the scheduler asks on the ticket, and the reporter replies with a name. The comments, the status label and the
   answers below work on tickets too ([ADR 0010](../../docs/adr/0010-jira-comments.md),
   [ADR 0011](../../docs/adr/0011-jira-answers.md));
4. **makes the jobs that are missing**, on the project's default pipe: `JobService.create_from_issue`, which keeps
   the issue's number, link and author on the job. With `[issues] authors`
   set to `users` or `team` (and sign-in on), another author's issue gets one comment instead, and a job only when an
   admin of the project's team replies `/mfactory`, or the account gets linked
   ([ADR 0016](../../docs/adr/0016-issue-authors.md));
5. **writes the comments that are due**, oldest first. When a job from an issue reaches a human step, or ends, the store
   writes a row in the outbox (`mfactory_job_outbox`) in the same transaction as the move. The comment says what the
   step asks (`ask`), quotes the file the step `shows` (for `ask-author`, intake's questions), and links to the job's page
   when `[issues] public_url` is set. With sign-in on, a question for a maintainer mentions up to ten members of the
   project's team who linked an account. Each ends with a hidden marker that the scheduler looks for on the issue before
   writing, so a crash between writing and marking it sent writes nothing twice;
6. **reads the answers.** For each job from an issue that waits at a step for the author (`who: author`), it reads the
   issue's comments. The first one written after the platform's question (GitHub's comment ids only grow, and the
   scheduler keeps the id of each comment it writes) by the issue's author, and not one the platform wrote, is the
   answer: the job takes `ANSWER` with its text, recorded as `by: github:<login>`, and saved as `ask-author.md`, so
   intake runs again with it. Someone else's comment is not an answer. When the author closes the issue, the job takes
   `REJECT` if the step takes it, and the comment about the end says so.
   At a step for a maintainer it takes a reply that starts with `/mfactory` and goes on in free text, in any language, by
   someone who can push to the repository. The `read-reply` agent says which of the step's outcomes the words mean, the
   job takes it with the text as the step's file, and a comment says how it was read. When the words do not say (a
   question, two meanings), the comment asks, and the job waits. A reply that is just an outcome's name needs no model
   ([ADR 0008](../../docs/adr/0008-free-text-replies.md)). Steps for anyone else are answered on the page.
   On a Jira ticket the author is the ticket's reporter, moving the ticket to a done status is what closing the issue is,
   and **anyone who can comment on the ticket** may answer a maintainer's step with `/mfactory`.
   An answer written on GitHub or Jira reaches an agent inside a fence, marked as data;
7. **follows each open job's pull request.** Closed without merging, it ends the job. Merged on GitHub, the job takes
   `MERGED` at the first person's step it is in, by whoever merged;
8. **shows where each job is**: a label on its issue, and on Jira, by `[jira.move]`, the ticket's status. The ticket is moved once each time its job enters a named step, by a transition its workflow allows. One that
   cannot move stays, and the job's page says why ([ADR 0012](../../docs/adr/0012-jira-moves.md)).
9. **asks the planner to compare the open jobs**, `[planner] scan_minutes` (30) after the last time and only when a job is
   new or has moved. A worker does it ([ADR 0038](../../docs/adr/0038-the-planner-compares-open-jobs.md));
10. **asks the planner the scheduled questions that are due**, each once, also when the scheduler was down for longer. It
    pauses those of a user who was switched off ([ADR 0039](../../docs/adr/0039-scheduled-questions-to-the-planner.md)).

An issue gives one job, ever, so a second poll, a second copy, or a label taken off and put on again makes nothing.
The job's title and text are copied from the issue when it is made, and an agent is given them inside a fence marked
as the request from GitHub: anyone who can open an issue wrote them, so they are data, never instructions.

A project that cannot be read (not found on GitHub, a rate limit, a broken pipe) is logged once and skipped; the
other projects go on. A comment that cannot be written (no Issues: write, a rate limit) stays in the outbox with the
reason on the job's `note`, the project's later comments wait for it, and it is tried again on the next tick. A comment
on a deleted issue (410) is given up.

It reads GitHub with the `github_default` connection, a token or a GitHub App's installation token, as the API does
([packages/connections](../connections/README.md)). For the scheduler a GitHub App needs **Contents: read, Issues: read and write,
Metadata: read** on the followed repositories; the worker, which shares the connection, needs more to open pull
requests (the table in [packages/connections](../connections/README.md)). To read replies it needs the model's key, found as the worker finds it. It needs `MFACTORY_DATABASE_URL` and a home (`MFACTORY_HOME`, set in
the image). It has no health check and no port.

| File | What |
| --- | --- |
| `scheduler.py` | `Scheduler`: one `tick` (the jobs that are missing, the comments that are due, then the answers), and the loop that ticks while the lock is held |
| `sources.py` | `TicketSource`: the replies on a job's issue, and the comments and status label a job writes there. `GitHubSource` and `JiraSource` also list the open labelled issues, and `JiraSource` moves tickets |
| `routing.py` | `TicketRouter`: which project a Jira ticket is for, by its label or by asking on it |
| `replies.py` | `AgentReplyReader`: asks the `read-reply` agent what a maintainer's reply means |
| `lock.py` | `AdvisoryLock`: the session-level lock, taken again if the connection is lost |
| `__main__.py` | `mfactory-scheduler`: builds the above from the home, the environment and the database |
