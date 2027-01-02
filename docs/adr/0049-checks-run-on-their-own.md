# 0049: A worker ends the `checks` step, and asks a person when nothing can tell

- Status: accepted, 2027-01-02
- Builds on [0005](0005-executors.md), decisions 2, 6 and 11.

## Context

Every job stopped after `build`. A person read the pull request's CI and reported `PASS` or `FAIL`, also when all of it
was green. 0005 decided that the platform runs the checks, and left open what happens when there is nothing to go by.

## Decision

1. **The step says what to check.** `ci: wait` takes the repository's own CI, and `commands` are shell lines run in the
   sandbox. With both, both must pass. With neither, a person does the step, as before. The built-in pipe says
   `ci: wait`, and no commands: only the project knows its own.
2. **CI first, then the commands.** The commands then run once, when CI is green, and no half result has to be kept
   between two looks.
3. **What is checked is the job's `head_sha`,** never the tip of the branch, and `<step>.md` names it.
4. **`FAIL` is for what the code can be at fault for,** because it sends the job back to an agent that changes the code.
   No check within 5 minutes and no commands, CI that did not end in `timeout_minutes`, a check that was cancelled or
   needs an approval, and a job with no commit are given to a person. The job waits at the same step, with the reason.
5. **Every check GitHub shows counts,** required or not. The check suites are read too: while one job of a workflow
   waits for another, only the suite says that CI is not over.
6. **What a command or a check printed is data.** The repository's code wrote it, perhaps changed by an agent, and the
   next agents are given it inside a fence.
7. **No coding tool ends the step.** `report_outcome` refuses it: who wrote the code is not who says it passed. A person
   still may, on the Jobs page.

## Consequences

- New jobs on the built-in pipe, and on pipes that extend it, go on without a person once CI is green. Jobs that had
  started keep their pipe, and wait for a person.
- A GitHub App needs two more permissions, Checks: read and Commit statuses: read, and each installation has to accept
  them. Until then the step waits and says so. With Actions: read, a failed check's log reaches the next agent;
  without it, only its link does.
- An optional check that never ends holds the job until `timeout_minutes`, and then a person looks.
- A worker is held while the commands run, as it is by an agent, but not while CI does.
- A person's push to the branch is not checked yet: the step looks at the commit the platform made.

## Alternatives

- **No CI and no commands is `PASS`,** with a note. Repositories without CI would not stop, and with the `merge` step on
  they would merge code that nothing looked at.
- **CI that does not end is `FAIL`.** The build agent would be asked to mend code that may have nothing wrong with it.
