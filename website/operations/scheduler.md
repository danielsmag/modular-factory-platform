# Scheduler

`mfactory-scheduler` turns open GitHub issues into jobs, comments on the issue when its job needs a person or ends, and takes the author's reply as the answer.

Every `[refresh] seconds` (60 by default) it:

1. Holds a PostgreSQL advisory lock. One working copy; a second waits.
2. Loads the home's projects.
3. Lists each project's open issues with its label. With `jira_default`, labelled Jira tickets too.
4. Makes the jobs that are missing, on the project's default pipe.
5. Writes the comments that are due.
6. Reads the answers.
7. Follows each open job's pull request. Closed without merging, it ends the job. Merged on GitHub, the job takes `MERGED` at the first person's step it is in.
8. Shows where each job is: a label on its issue, and on Jira the ticket's status when `[jira.move]` names the step.

An issue gives one job, ever. A second poll, a second copy, or a label taken off and put on again makes nothing.

## What it needs

- `github_default` with Contents: read, Issues: read and write, Metadata: read
- A model key, found as the worker finds it, to read maintainer replies
- `MFACTORY_DATABASE_URL` and the home

It has no health check and no port. It never reads the web page.

A project that cannot be read is logged once and skipped. The other projects go on.

A comment that cannot be written stays in the outbox, with the reason on the job's note, and is tried again on the next tick.

## Next

- [GitHub and Jira](/guides/github-and-jira)
- [Jobs](/concepts/jobs)
