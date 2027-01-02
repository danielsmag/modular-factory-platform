# 0036: The planner answers people's questions as the person who asks

- Status: accepted, 2027-01-02
- Extends [0032](0032-ask-a-jobs-agent.md). Point 4 is replaced by [0037](0037-the-planner-changes-jobs.md).

## Context

To learn what happened to a job, or which jobs wait and why, a person opened page after page. A coding tool could ask
over MCP, but nothing in the page could. An agent can look things up and explain them, but it must not become a way
around who may see what, and the text it reads (issues, files, what other agents wrote) comes from people who may try to
steer it.

## Decision

1. `planner` is a default agent. It is no step of a pipe. A home changes its prompt, model and caps with
   `extends: planner`, and deploys it as any other.
2. It runs in the worker, on a thread of its own, through the same `AgentRunner` as every agent. The API keeps a message
   in `mfactory_planner_messages` and a worker takes it. A message is tried once.
3. It acts as the person who asked. Their rights are looked up when the message is answered, not when it was sent.
   With sign-in on, a message with no active user behind it is refused.
4. It only reads, with the tools of `FactoryReads` in core. The MCP tools use the same class, so the two cannot answer
   differently.
5. What a tool gives is fenced as data. The tools and the connections that a home adds to the agent are not given to it:
   they do not know who asks.
6. A conversation is only its owner's. Messages are redacted before they are kept, and so are answers.
7. `[planner] enabled = false` turns it off.

## Consequences

- An answer needs a running worker and a model key, and spends tokens. They are kept on the message, and not on a job.
- The planner can be wrong, or steered by a text it reads, in what it says. It cannot show what the asker may not see,
  and it cannot change anything. A link in an answer may still lead anywhere: the page shows its address, and loads
  nothing by itself.
- With sign-in off everybody sees everything, every conversation too.
- The page shows an answer when it is complete, and until then what the planner has looked at.
- A new thing to read has to be a method of `FactoryReads`, which then also suits an MCP tool.
