# 0038: The planner compares the open jobs, and people decide about what it finds

- Status: accepted, 2027-01-02
- Extends [0035](0035-people-stop-jobs.md), [0036](0036-the-planner.md) and [0037](0037-the-planner-changes-jobs.md).

## Context

Two issues can ask for the same thing in other words, and a job can need what another one is still making. Nobody
notices until two pull requests collide. A person who asks the planner gets an answer, but has to think of asking.

## Decision

1. The scheduler asks for a scan `[planner] scan_minutes` (30) after the last one, and only when an open job was made or
   has moved since the last scan that worked. 0 turns scans off. A scan is a row in `mfactory_planner_messages` with
   `source = scan`, and a worker does it with the `planner` agent, on a thread apart from the chat's.
2. A scan acts for nobody and sees every open job. So it gets no tool that changes one: only `job_status`,
   `read_job_file` and `report_finding`. What a message may do depends on its `source`, which no route sets.
3. A finding is a suggestion, in `mfactory_planner_findings`: a job is a `duplicate` of another, or `depends` on it. A
   pair is kept once for each kind, in either order, so one that was turned down does not come back.
4. It shows to whoever sees both jobs, and nobody else. It is `gone` when one of the jobs ends, or already waits for the
   other.
5. One person decides for all: hold the job until the other is done, stop it as a duplicate, or turn the finding down.
   Holding and stopping go through `JobActions` as that person, so the page's checks hold. All three are in the job's
   log with `via = finding`.
6. What the planner wrote is shown on the page only. The reason on a job or its issue names the other job, and no more.
7. The home page lists on top what a person has to see to: open findings, project problems, and the jobs that
   `JobActions.need` names for the reader. That rule is in core beside the rules of who may do what, so an approval is
   only shown to someone who may give it.

## Consequences

- Scans spend model tokens with nobody asking: on a busy platform up to 48 a day, each with up to 200 jobs in it. A
  larger `scan_minutes` costs less.
- A job's text can steer a scan into a false finding, or into quoting a third job in one. At most 10 findings come from
  a scan, each is short, and nothing happens until a person agrees. But a reader may be shown a line of a job they
  cannot open.
- A scan is given the first 500 characters of a job. It can miss what stands further down, and it can be wrong.
- Anybody who sees both jobs can turn a finding down for everyone. The Planner page says who did.
- `GET /planner.json` has a new body, and `DashboardSource` no longer has `planner()`: neither ever held anything.
