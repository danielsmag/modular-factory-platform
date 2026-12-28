# 0025: Agents use other systems over MCP

- Status: accepted, 2026-12-28

## Context

An agent could read its request and, with a workspace, one repository. Looking up a ticket or a page needed a Python
function in the agent's `tools.py`, written again for each system. Most systems now offer an MCP server.

## Decision

1. The platform is an MCP client. An `mcp` connection holds a server's address, token and headers. Only servers reached
   over HTTPS (or HTTP to a service beside the platform): one started as a program would run beside the worker's keys.
2. `agent.yaml` names the connections an agent may use: `read`, or the tools by name. No agent has one by default.
3. `read` is every tool the server marks as read-only. A tool with no mark counts as one that writes.
4. A connection that cannot be used parks the step with the reason. A tool that fails during a run answers with it.
5. **A job whose agent used a connection, on a repository that is not private, keeps its agents' text off GitHub.** The
   request is written by anyone who can open an issue, and could ask an agent to repeat what it read. The job is marked
   before the run and stays marked, as later steps read what that run wrote; so do its sub jobs and its parent. Comments
   then say only that the text is on the job's page, and a pull request has no summary.
6. The client is the `mcp` SDK, already used to serve `/mcp`. `langchain.mcp` is in beta and brings FastMCP.

## Consequences

- An agent can reach everything its token can. The credential is what limits it, not the prompt.
- What a tool answers is kept in the run's trace, so whoever sees the job can read it.
- Rule 5 does not cover what a `build` agent with a connection writes into the code or its commits. Give a connection to
  a `write` agent on a public repository only when all it can read may be public.
- Jira tickets are not treated as public.
- A repository whose visibility cannot be read is treated as public.
- The repository's hooks do not run around these tools.

## Alternatives

- **A client of our own for each system.** More code for every system added.
- **Comment as usual and ask the agent not to repeat.** An issue's text can talk an agent out of that.
