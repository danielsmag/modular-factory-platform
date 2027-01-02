# 0046: A job has an effort

- Status: accepted, 2027-01-02
- Builds on [0043](0043-job-priority.md) and [0045](0045-monthly-budgets.md).

## Context

A budget stops a project that spent too much, but nothing let people spend less on one job. Current models take an
effort: how much they think and do before they answer, and so how many tokens they use. Every job ran at each model's own
default, from a typo to a new feature.

## Decision

1. A job has an effort: `default`, `low`, `medium` or `high`. `default` sends nothing, so every job runs as before until
   someone chooses.
2. It follows the priority: anyone who sees an open job may change it, each change is logged, and a sub job starts with
   its parent's. The planner can change it too, and choose it for a job it starts.
3. It counts from the job's next agent run. An agent at work keeps what it started with.
4. It is sent only to a model known to take it: LangChain's profile of the model lists the level, or the model is one of
   the few in `TAKE_EFFORT`, whose maker documents it and whose profile does not yet. Any other model runs without it,
   because one that takes none refuses the whole call.
5. The run's trace says which effort was used, or that it was not and why.

## Consequences

- What the default is depends on the model: high for Claude Sonnet 5.5, which the default agents use, and medium for
  Opus 5.5, Opus 5.6, Sonnet 5.6 and Haiku 5.5. So `high` can cost more than `default`, and `medium` can be the same.
- A low effort may do worse on hard work, and a step that fails and runs again is not cheaper.
- A new model takes no effort here until LangChain's profile or `TAKE_EFFORT` has it. The trace says so.
- `xhigh` and `max`, which some models have, are not offered.
- It is one effort for all the job's agents. An agent cannot have its own in `agent.yaml`, and an eval runs at the
  default.
- It does not reach agents that run elsewhere, questions about a run, or the planner itself.
- A coding tool sees it over MCP, and cannot set it.
