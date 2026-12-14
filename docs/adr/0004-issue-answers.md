# 0004: The author's reply on the issue answers the job

- Status: accepted, 2026-12-14
- Decides: how a job that waits for the author of its GitHub issue gets its answer. Builds on
  [0003](0003-issue-comments.md); changes its point 7. Narrows [0001](0001-jobs-engine.md)'s point 6.

## Context

A job from an issue asks its author a question on the issue (0003). Making the author open the platform's page to answer
defeats the point of asking there. GitHub knows who wrote each comment, which the platform cannot know about a person
on its own page, where `by` is recorded as given.

## Decision

1. **A reply on the issue answers an `author` step.** For each job from an issue that waits at a step whose `who`
   includes `author`, the scheduler reads the issue's comments on each tick. The first one written after the platform's
   question, by the issue's author, and not one the platform wrote, is the answer: `JobService.report` with `ANSWER`,
   the comment's text, and `by` set to `github:<login>`. The text is saved as `<step>.md` (`ask-author.md`), so intake
   runs again with it. Later replies are not answers, unless the job comes back to the step and asks again.
2. **"After the question" is by comment id.** GitHub's comment ids only grow. The scheduler keeps the id of each comment
   it writes (`mfactory_job_outbox.comment_id`, migration 0006), and an answer has a larger id. Clocks are not asked: a
   reply that lands while the platform was down still counts, and a comment the author wrote before the question does
   not. A comment written before the ids were kept (no id) counts from when its comment was made ready.
3. **`who` is enforced at `author` steps**, because GitHub says who wrote a reply. Someone else's comment is not an
   answer. A platform comment is told by its hidden marker as the last, unquoted line (a reply that quotes our comment
   has `> ` before it), which matters when a token's owner is the issue's author. Steps for anyone else (a maintainer:
   approve, ready-to-merge) are still answered on the page, where `who` is shown and not checked.
4. **Closing the issue rejects the job.** When the issue's author closes it while the job waits at an `author` step that
   takes `REJECT`, the job takes `REJECT` with a text that says so, and 0003's comment about the end quotes it. A
   close by anyone else does nothing: a maintainer has the page. The issue is looked at only when it is no longer in the
   list of open labelled issues the scheduler reads anyway, so an open issue costs no extra request.
5. **The reply is data.** It was written by someone outside the factory, so when it reaches an agent as an earlier step's
   file, `input_text` puts it inside a fence, longer than any run of backticks inside it, marked as written on GitHub.
   That is decided from the step's last move being by `github:<login>`: an answer given on the page is not fenced.
6. **The page can still answer.** The job page says replies come from the issue at an `author` step, and its history
   shows "answered on GitHub by @login". `report_outcome` in the MCP tools still refuses human steps.

## Consequences

- A reply is taken within one refresh (60 s) of being written. It costs one request for the comments per waiting job
  per tick, none for the issue unless it left the open list.
- A reply that is not meant as an answer is one anyway, if it is the author's first after the question. That is why
  the question says to reply to answer.
- The author editing a reply after it was taken changes nothing.

## Alternatives

- **Ask the author to use the page.** Needs a login the platform does not have, and takes the author off the issue.
- **Take any commenter's reply.** Fast to build, and anyone who can comment could steer a job. `who: author` would
  mean nothing.
- **Compare timestamps with the platform's.** The clocks differ, and a reply written while the platform was down
  would be missed.
