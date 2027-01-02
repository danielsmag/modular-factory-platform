# 0042: A desk also shows the jobs its teams hold

- Status: accepted, 2027-01-02
- Extends [0019](0019-job-desks.md), [0021](0021-jobs-wait.md) and [0022](0022-sub-jobs.md).

## Context

A desk showed the jobs of its projects only. A sub job is often a job of the project that asked, so the team it was
given to did not find it on its own desk, only in the alerts and under "Assigned to me".

## Decision

1. A desk also shows the jobs of any project that are assigned to one of its teams, or wait for one.
2. Only who is in that team sees them there, and the organization's admin. Being on the desk by name, or through another
   team, does not open them: a desk gives its projects, not its teams' jobs.

## Consequences

- Nobody sees a job they could not see before.
- Two people on one desk may see different jobs on it.
- A finished job stays on the desk of the team it is assigned to. One that only waited for the team leaves it when the
  wait ends.
- A job assigned to a person is not on a desk for that. It is under "Assigned to me", as before.
- A desk with teams and no projects is of use: it shows what others gave those teams.
