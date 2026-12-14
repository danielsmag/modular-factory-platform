# 0003: The platform comments on a job's issue through an outbox

- Status: accepted, 2026-12-14
- Decides: how a job from a GitHub issue tells the issue when it needs a person and when it ends. Builds on
  [0002](0002-issue-jobs.md).

## Context

A job made from an issue now runs, but the person who opened the issue hears nothing. When intake needs an answer, or
the job is rejected or done, the issue should say so. Writing to GitHub can fail (no permission, a rate limit, GitHub
down), and the platform must not lose a comment, write one twice, or refuse to move a job because GitHub is down.

## Decision

1. **When:** a job from an issue gets one comment each time a move leaves it at a human step (`ask`), and one when it
   ends (`done`, `rejected` or `failed`). The text is the step's `ask`, the file its `shows` names (for `ask-author`,
   intake's questions) quoted, and for an end how it ended. It links to the job's page when `[issues] public_url`
   says where the page is.
2. **An outbox, written by the store.** `JobStore.save` writes a row in `mfactory_job_outbox` in the same
   transaction as the move, so a move is never saved without its comment, and a comment never describes a move that
   did not happen. `(job_id, version)` is unique: a move has at most one comment. The text is built in
   `mfactory_core.jobs.comments`, which every path that saves a job (the API, the MCP tools, the worker) passes
   through the store to reach.
3. **The scheduler writes the outbox**, oldest first, on each tick, and marks each row sent. The API and the worker
   never call GitHub to comment, so GitHub being down never blocks a move.
4. **Once, even across a crash.** A crash between writing a comment and marking it sent would write it twice, so each
   comment ends with a hidden marker, `<!-- mfactory job 12 v5 <token> -->`, and the scheduler looks for it on the
   issue before writing. The token is made up with the row and kept in the database, so nobody else can write a
   comment that passes for ours and make the platform skip a comment.
5. **A failure waits.** A comment that cannot be written (403 without Issues: write, a rate limit, GitHub down) stays
   in the outbox, is tried again on the next tick, and its error is the job's `note` while the job is still at that
   move. The project's later comments wait for it, so an issue's comments stay in order. A 410 (the issue was
   deleted) is given up, since no later try can write it.
6. **Quoted, and inert.** The quoted text was written by an agent that read an issue, so it goes in a blockquote with
   a zero-width space after each `@` that would mention someone, and is cut at 4,000 characters.
7. **Answers stay on the page for now.** Every comment says to answer on the job's page. Taking the author's reply on
   the issue as the answer comes next, and with it author steps say to reply on the issue
   ([0004](0004-issue-answers.md)).

## Consequences

- The GitHub App needs Issues: read **and write**; a token needs `repo` (classic) or Issues: read and write
  (fine-grained). Without it, jobs are still made and run, and each comment waits with GitHub's refusal on the job.
- Comments come from `<app>[bot]`, or from the token's owner.
- A comment is written at most about one refresh (60 s) after its move.
- A job moved by a person on the page comments on its issue the same as one moved by a worker.

## Alternatives

- **Comment from the code that moves the job.** Simple, but a crash between the move and the comment loses it, GitHub
  being down would fail or slow the move, and each of the API, the MCP tools and the worker would have to remember.
- **A comment for every history entry.** Too noisy: an issue would get a comment each time an agent finished a step.
- **Webhooks and a public address**, so comments and replies are instant. They need a public address and signature
  checks; the App can take them later.
