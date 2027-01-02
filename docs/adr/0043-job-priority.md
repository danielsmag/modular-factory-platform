# 0043: A job has a priority

- Status: accepted, 2027-01-02
- Extends [0021](0021-jobs-wait.md), [0022](0022-sub-jobs.md) and [0035](0035-people-stop-jobs.md).

## Context

A team that gets jobs from others could not tell what to do first, and a worker took the job that had waited longest,
so urgent work stood in line behind the rest.

## Decision

1. A job is `urgent`, `high`, `normal` or `low`. It is `normal` unless someone says otherwise. Names, not a free number:
   each team would read a number in its own way.
2. Anyone who sees an open job may change it, as for its assignee, also with sign-in off. It is no move of the job, and
   it is logged.
3. A sub job takes its parent's priority when it is opened, however it is opened. Who opens one by hand may choose
   another. A later change of the parent does not reach it.
4. A worker takes the most urgent job that is ready, and among equals the one that has been ready longest. An agent at
   work is not interrupted.
5. On a desk the open jobs are in that order, and the alerts put urgent and high ones first.

## Consequences

- With urgent jobs always coming in, a low one may wait without end. Nothing raises it by itself.
- Nothing stops a team from calling everything urgent. The log says who did.
- A job from an issue or a ticket starts as `normal`, whatever its priority is in Jira.
- A list still has the newest jobs only, up to its limit: an old urgent job beyond it is not pulled in.
