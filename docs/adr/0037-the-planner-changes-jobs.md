# 0037: The planner changes jobs as the person who asks, and every change is logged

- Status: accepted, 2027-01-02
- Extends [0035](0035-people-stop-jobs.md) and [0027](0027-policies.md). Replaces point 4 of
  [0036](0036-the-planner.md): the planner no longer only reads.

## Context

Someone who asks the planner which jobs are duplicates wants to stop one next, and had to leave the chat to do it. But
the planner reads titles, issues and files that others wrote, and such a text may try to make it change something. A
model cannot be trusted to always tell the two apart.

## Decision

1. In the chat the planner may do to a job what the person who asks may do on the page: create, assign, pause, continue,
   open a sub job, answer a step, start agents on a sub job, and stop. It does so at once, with no second confirmation.
2. Each change goes through `JobActions` as that person, so the page's checks hold. The planner has no rights of its own.
3. Each change is in `mfactory_job_activity` with `via = planner` and the id of the message that asked. What the
   history shows, such as an approval, names the person "(through the planner)".
4. An answer to a step counts as the person's answer, also an approval. Over MCP it still does not.
5. One message makes at most 5 changes. One that is refused does not count.
6. The home's policies are asked about each call. The agent is `planner`, and a change is checked with the project, the
   pipe and the teams of its job. Calls that read are checked with no job. A policy file that cannot be read fails the
   message.
7. Only the chat changes jobs. What runs with nobody at the keyboard gets no tool that does.

## Consequences

- A text that steers the planner can make it change up to 5 jobs that the asker may change. The log and the panel show
  it, and a wait or an assignment can be taken back. A stop, an approval and the tokens of a new job cannot.
- A home that does not want that forbids the tools, in a file of `policies/`:

  ```yaml
  description: The planner only reads.
  agents: [planner]
  forbid:
    - tools: ["*"]
      writing: true
  ```

  With `[policies] mode = "log"`, as a new home starts, this refuses nothing.
- A policy attached by project, pipe or team does not hide anything from the planner's reading: what it may read is what
  the asker sees.
- A new change for the planner has to be a method of `JobActions` first.
