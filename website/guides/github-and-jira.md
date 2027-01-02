# GitHub and Jira

The scheduler turns labelled GitHub issues and Jira tickets into jobs, comments when a job needs a person or ends, and takes replies as answers.

## GitHub

1. Add `github_default`: a token, or a GitHub App. The scheduler needs Issues: read and write. `build` also needs Contents and Pull requests: read and write, and the checks need Checks and Commit statuses: read.
2. Follow the repository in `projects/`.
3. Open an issue and label it `factory`, unless `[issues] label` or the project's `issues: {label: ...}` says otherwise.

Pull requests are left out. A project with `issues: false` is not asked.

Set `[issues] public_url` to the page's address so comments can link to the job.

### Authors

`[issues] authors` is `anyone` by default. With `users` or `team` (and sign-in on), another author's issue gets one comment instead, and a job only when an admin of the project's team replies `/mfactory`.

### Answers

For a step with `who: author`, the first comment by the issue's author after the platform's question is the answer. Someone else's comment is not. Closing the issue takes `REJECT` if the step takes it.

At a maintainer's step, a reply that starts with `/mfactory` is read as one of the step's outcomes. A reply that is just an outcome's name needs no model. Steps for anyone else are answered on the page.

The job's title and text are copied from the issue. An agent is given them inside a fence marked as the request from GitHub: they are data, never instructions.

## Jira

Add `jira_default`: a Jira Cloud site, an account's email and its API token. The account needs Browse projects, and Add comments and Edit issues on projects whose tickets become jobs. To move tickets it needs Transition issues too.

Every ticket with the label that the account sees becomes a job. Give it only the Jira projects it needs, or set `[jira] enabled = false`.

A ticket goes to the project its label `project:<name>` names, or to the only project there is. Else the scheduler asks on the ticket.

Optional filters in `platform.toml`:

```toml
[jira]
label = "factory"
sprint = "open"                           # Scrum: only tickets in an open sprint
statuses = ["Selected for Development"]   # Kanban

[jira.move]
build = "In Development"
review = "Code Review"
done = "Done"
```

Name in `[jira.move]` only the steps you want. At any other step the ticket stays where it is.

On a Jira ticket the author is the reporter. Moving the ticket to a done status is what closing the issue is. Anyone who can comment on the ticket may answer a maintainer's step with `/mfactory`.

## Next

- [Scheduler](/operations/scheduler)
- [Connections](/concepts/connections)
- [platform.toml](/reference/platform-toml)
