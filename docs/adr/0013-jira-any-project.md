# 0013: A labelled Jira ticket needs no project set up for it

- Status: accepted, 2026-12-23
- Decides: which Jira tickets become jobs, and in which project. Changes point 1 of [0009](0009-jira-jobs.md) and where
  [0012](0012-jira-moves.md) finds `move`.

## Context

A GitHub issue is in the repository it is about. A Jira ticket is not, and 0009 made each project name its Jira project.
Teams do not split their Jira projects by repository, so that tied together two things that change apart.

## Decision

1. **The connection and a label are enough.** With a `jira_default` connection, every open ticket with the label (`factory`)
   becomes a job, in any Jira project the account sees. `[jira] enabled = false` turns this off.
2. **Which project a ticket is for**, in this order: its label `project:<name>`; the only project there is; the reporter's
   answer. The platform asks on the ticket once, and no job is made until it knows.
3. **The answer has to be just the name.** A name guessed out of a sentence could start work in the wrong repository. Any
   other reply is told so, once.
4. **The ticket holds what was asked.** The question carries a marker, as the other comments do, so there is no table for
   tickets that wait, and a restart asks nothing twice.
5. **One ticket gives one job in the whole platform**, not one in each project, whatever its labels say later.
6. **The settings are the platform's**, in `[jira]` of `platform.toml`: `label`, `sprint`, `statuses` and `[jira.move]`. All
   are optional.
7. **A project's `jira:` key still works**, for a Jira project that belongs to one project. Its tickets are left to that key,
   so its filters hold. Its `move`, when it has one, is used in place of the platform's.

## Consequences

- A platform that has a `jira_default` connection only for the Board starts to take tickets with the label.
- Anyone who can label a ticket the account sees can start a job. Give the account only the Jira projects it needs.
- The question lists the names of the platform's projects to whoever can read the ticket.
- Until it is answered, a ticket costs one request on each tick.

## Alternatives

- **A model picks the project from the text.** A wrong pick spends money and writes code in the wrong repository.
- **One ticket, several projects.** Comments, replies and board moves all speak of one job. Left for when it is needed.
