# 0035: A person can stop a job, and every change a person makes is logged

- Status: accepted, 2027-01-02
- Extends [0021](0021-jobs-wait.md) and [0022](0022-sub-jobs.md).

## Context

A job ended only through its pipe. Two jobs for the same work both ran to the end, or one waited for ever, unless a
person reached a step that took `REJECT`. And only the moves of a job were kept: nothing said who assigned it, who made
it wait, or whether a change came from the page or from a coding tool.

## Decision

1. A person may stop an open job at any step, also while it waits. It ends as `rejected`. The history says `STOP`, who
   did it and why. No pipe declares `STOP`, and no step takes it as an outcome.
2. A reason is required, or the job it duplicates, which whoever asks has to see. The job's issue gets the usual comment
   that it ended, with the reason.
3. Who may answer a maintainer's step of the job may stop it. With sign-in off, anyone.
4. An agent at work on the job is not interrupted: its result is dropped. Sub jobs go on, and the pull request stays
   open.
5. Every change a person makes to a job goes through `JobActions` in core, from the page and over MCP. It checks who may,
   and writes one row to `mfactory_job_activity`: who, when, through what, and what was asked.
6. What the worker and the scheduler do by themselves is not in that log. The history and the runs have it.

## Consequences

- A stopped job cannot be started again. Make a new one.
- A stopped sub job leaves its parent paused, as a rejected one does.
- The agent of a stopped job spends tokens until its step ends.
- The log is written after the change, in a transaction of its own. If the database goes away between the two, the change
  stands and only the process's log has the line.
- A new way to change a job has to be a method of `JobActions`, or it is neither checked nor logged.
- No tool stops a job over MCP yet.
