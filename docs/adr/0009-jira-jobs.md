# 0009: Labelled Jira tickets become jobs

- Status: accepted, 2026-12-23; the `jira:` key of a project was replaced by [0013](0013-jira-any-project.md)
- Decides: how a Jira ticket becomes a job. Extends [0002](0002-issue-jobs.md), which does it for GitHub issues.

## Context

Teams that plan in Jira have to copy a ticket into GitHub, or into the New job form, to give it to the factory. Jira is
only a read-only block on the Board.

## Decision

1. **A project opts in** with `jira: {project: ABC}`. Its code stays in its GitHub repository; `issues: false` turns
   GitHub issues off, and without it both are followed.
2. **Which tickets:** those of the Jira project with the label (`[issues] label` unless `jira.label` names another) whose
   status is not in Jira's Done category. `sprint: open` takes only tickets in an open sprint, so a Scrum backlog can be
   labelled ahead. `from: [status, ...]` takes only tickets in those statuses, for a Kanban board's own ready column.
   Both only decide which tickets start a job.
3. **One ticket gives a project one job, ever.** A job's issue is named by its tracker and its key there (`github`, `12`;
   `jira`, `ABC-12`), and the unique index is on the project and that pair. Two projects that follow the same Jira
   project with the same label are a problem the loader reports: the first keeps it.
4. **The site and the account** are the `jira_default` connection's (Jira Cloud, an email and an API token), read on each
   tick. With none, a project's tickets are skipped, once in the log, and its GitHub issues go on.
5. **A tracker is a `TicketSource`** in the scheduler. One that fails never holds up the other.
6. **The text is data.** A description comes as Atlassian Document Format and is kept as Markdown-like text. It is copied
   once and fenced for an agent, as an issue's is.
7. **Nothing is written on the ticket yet**, and no reply is read from it: such a job is answered on its page. Its pull
   request links the ticket, and its commit names the key.

## Consequences

- The account needs *Browse projects* on the Jira project.
- Jira's search can lag, so a ticket may be taken a tick late.
- At most the 1,000 newest matching tickets are read.
- A ticket moved to another Jira project gets another key, and so can make a second job there if it is followed.

## Alternatives

- **A JQL filter per project.** It can say anything, including things that are wrong in ways only Jira can tell.
- **Webhooks.** They need a public address, as for GitHub (0002).
