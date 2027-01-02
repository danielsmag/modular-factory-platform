# 0040: A coding tool may ask the planner, which only reads there

- Status: accepted, 2027-01-02
- Extends [0036](0036-the-planner.md) and [0037](0037-the-planner-changes-jobs.md). Follows
  [0032](0032-ask-a-jobs-agent.md) in how a question is asked.

## Context

People also want to ask the planner from Claude Code, Cursor or Codex. There another model writes the question, and it
may have read a text that tries to steer it. In the page's chat the planner changes jobs at once, because a person asked
for it in their own words. Over MCP nobody can know that a person did.

## Decision

1. `ask_planner` asks the planner as the user of the API token, and `read_planner_answer` gives an answer that took
   longer than 45 seconds. A question is a message with `source = mcp`, which a worker answers on a thread of its own.
2. For such a message the planner gets only the tools that read. It cannot change a job or schedule a question, and
   says what to write in the page's chat instead.
3. A conversation goes on only where it began. A tool can neither read a chat of the page nor add to one, so it cannot
   say "yes, do it" there, and the page does not list the conversations of a tool.
4. `list_findings` and `job_log` are tools too, and cost nothing. A tool cannot decide about a finding.

## Consequences

- `ask_planner` is marked as a tool that writes, as `ask_agent` is: it spends model tokens, so a client asks first.
- Over MCP the tools `create_job` and `report_outcome` still change jobs, under their own rules. They do not go through
  the planner.
- Most questions of a coding tool are answered by the tools that read, without a second model. The shipped skills say so.
