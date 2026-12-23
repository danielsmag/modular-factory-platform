# 0012: The Jira ticket moves with its job

- Status: accepted, 2026-12-23; `move` is in `platform.toml` since [0013](0013-jira-any-project.md)
- Decides: how a job moves its Jira ticket on the board, and how a job learns that its pull request was merged. Builds on
  [0009](0009-jira-jobs.md); changes point 4 of [0011](0011-jira-answers.md).

## Decision

1. **A project says which status each step gets**, with `jira: {move: {build: In Development, done: Done}}`. The left side
   is a step of the pipe, or `done`, `rejected` or `failed`; the right side is the status's name in Jira. Without `move`
   no ticket is ever moved, and at a step that is not named the ticket stays where it is.
2. **Statuses, not columns.** A column of a Kanban or a Scrum board shows statuses, so the board follows and the platform
   needs no board id. It never puts a ticket in a sprint or takes it out.
3. **Once for each move of the job.** The job's row keeps the version its ticket was last seen to for. A job that comes back
   to a step moves its ticket back too, a person who drags the ticket is not undone, and a restart moves nothing. A step
   passed between two ticks is skipped. A job made before `move` was added moves its ticket from its next step on.
4. **The workflow decides.** The platform makes the transition that leads straight to the status. When there is none, or it
   needs a field, the ticket stays, the job goes on, and its page says why. Jira being down, or refusing the account, is
   tried again.
5. **A done status the platform gives does not reject.** A status that `move` names for a step is left out of 0011's rule
   that a done ticket rejects. One named for an end still counts: only a person puts an open job's ticket there.
6. **A pull request merged on GitHub is reported.** The job takes `MERGED`, by whoever merged, at the first step of a person's
   it is in. Until now someone had to say so on the page, so `done` would have come late or never. This holds for jobs from
   GitHub too. It is reported once in a job, so a person decides at a step after the merge.

## Consequences

- The account needs *Transition issues* on the Jira projects whose tickets it moves.
- A status renamed in Jira has to be renamed in the project.
- A name in `move` that is not a step of the job's pipe is logged once: pipes and projects are loaded apart.

## Alternatives

- **Find a way through several transitions.** Each one can have its own rules and notifications.
- **Move the job when a person drags the ticket.** A drag says too little: which outcome, and why.
