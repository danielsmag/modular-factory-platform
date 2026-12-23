# 0010: A job tells its Jira ticket how it goes

- Status: accepted, 2026-12-23
- Decides: how a job writes on its Jira ticket. Builds on [0009](0009-jira-jobs.md), whose point 7 it changes, and on the
  outbox of [0003](0003-issue-comments.md).

## Decision

1. **The same comments, through the same outbox.** A ticket gets a comment when its job waits for a person and when it
   ends. A comment that fails waits, and only that project's later Jira comments wait with it; its GitHub ones go on.
2. **Sent as Atlassian Document Format**, made from the Markdown the platform already writes. Tables stay as they are, in
   a code block. The text can mention nobody and load no image, as an agent wrote part of it.
3. **The marker can be seen.** Jira has no comment that hides a line, so the last line reads `mfactory job 12 v5 <token>`.
   The scheduler looks for it before writing, so a crash never writes a comment twice. Jira's comment properties would
   hide it, but reading them with the list of comments is not documented.
4. **A status label**, `mfactory:spec-approval`: without the space GitHub's has, which Jira does not allow. The new one is
   put on and the old one taken off in one edit.
5. **Some refusals are final.** A comment answered with 404 (the ticket is gone, or the account cannot see it), 400 or 413
   is given up and logged, so one ticket does not hold up the others. A ticket that cannot be edited keeps the label it
   has. Anything else (401, 403, a rate limit, Jira down) is tried again.
6. **Answers stay on the job's page for now**, and the comment says so.

## Consequences

- The account needs *Add comments* and *Edit issues* as well as *Browse projects*.
- Jira may email a ticket's watchers about each label change. Turning that off takes a project administrator's account.
- A step's file is cut at 30,000 characters in a comment; the whole text is on the page.
- In a Jira Service Management project, customers would see these comments. Do not follow one.
