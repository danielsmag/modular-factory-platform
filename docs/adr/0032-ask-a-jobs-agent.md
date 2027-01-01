# 0032: A job's agent can be asked about its run

- Status: accepted, 2027-01-01

## Context

A run's trace shows what an agent did, and a person or their coding tool can read it. Nobody could ask the agent itself:
it is given its input once, answers and ends.

## Decision

1. `ask_agent` on the MCP server asks the agent of a step's latest run a question, and more in the same conversation.
   `read_answer` gives an answer that took longer than 45 seconds.
2. The agent is started again for each question: its prompt and model as deployed when the run began, the step's input as
   it was then, the run's trace and the earlier questions. It does not remember, and the tool says so.
3. It only answers. It gets no tools, workspace or connections, so no policy is asked.
4. The answer is no part of the job. No step reads it, it is never put on GitHub or Jira, and the job's version, step and
   cost do not change. The question keeps its own tokens and cost.
5. A worker answers, on a second thread. The API still runs no agents. The question is a row, so an answer survives a
   client that went away.
6. Whoever sees the job may ask and may read every question of it. A job takes 50 questions, and a conversation one at a
   time. A question is tried once, because asking again costs again.
7. A remote agent ([0030](0030-remote-agents.md)) cannot be asked.

## Consequences

- An answer about "why" is a reading of the record. It can be wrong in a way that sounds sure.
- A long run is cut: the oldest events are left out first, and the agent is told.
- After retention removes a run's events, the agent has only the job's files to go by.
- Seeing a job is enough to spend tokens on it, up to the cap.
