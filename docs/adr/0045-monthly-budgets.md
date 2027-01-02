# 0045: A project and the organization have a monthly budget

- Status: accepted, 2027-01-02
- Builds on [0006](0006-tracing.md). Extends [0037](0037-the-planner-changes-jobs.md): the planner also changes budgets.

## Context

An agent may have a cap on the tokens of one run, but nothing limited what a project, or the whole organization, spent
in a month. The estimated cost of each run, question and planner message was kept, and nobody summed it.

## Decision

1. A budget is a number of dollars for a calendar month, in UTC. A project may have one, and so may the organization.
   There is none until somebody sets it. With 0, no agent starts.
2. What a project spent is the cost of its jobs' runs and of the questions about them. The organization's is every
   project together, and the planner.
3. Before a run starts, the worker looks at both budgets. When one is reached the job waits, with the reason on it, and
   does not lose a try. It looks again every 5 minutes, so the job goes on by itself after a raise or in a new month.
   Questions to an agent and to the planner are refused with the same reason.
4. An agent at work is not stopped: what its step cost so far would be lost, and spent again.
5. An admin of the organization sets budgets, in Settings or by asking the planner in the chat, which has no more rights
   than they do. They are kept in the database and not in the home's files, so that a raise works at once. Every value
   is kept, with who set it, when, and through what.
6. Admins are warned on the home page, and by the planner in the chat, when a budget is reached or is expected to be
   this month. What to expect is worked out from the last 7 days and not by a model, so it costs nothing and comes also
   when the planner may not run.

## Consequences

- The costs are estimates from list prices. The bill may differ, and the provider's own limit is still worth setting.
- Runs at work when a budget is reached go over it, the more so with several workers.
- Some costs are not known: a model with no price in `[prices]`, a server that does not say how many tokens it used, and
  agents that run elsewhere. The page counts such runs and leaves them out of the sums. A budget does not hold back an
  agent that runs elsewhere either.
- The scheduler's reading of a reply is neither counted nor held back, and evals run with the developer's own key.
- When the organization's budget is reached the planner may not run, so it cannot raise it. An admin does, in Settings.
- One expensive day makes the expected cost high for a week.
- The worker now asks every OpenAI-compatible server for the tokens of a streamed answer. One that refuses
  `stream_options` can no longer be used.
