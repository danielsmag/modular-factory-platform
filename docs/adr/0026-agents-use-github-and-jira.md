# 0026: Agents use GitHub and Jira through the connections already made

- Status: accepted, 2026-12-28
- Extends [0025](0025-agents-use-other-systems.md).

## Context

0025 lets an agent use any MCP server through an `mcp` connection. GitHub and Atlassian host their own, and the platform
already holds `github`, `github_app` and `jira` connections.

## Decision

1. `agent.yaml` may name a `github`, `github_app` or `jira` connection. The server's address comes with the type, so
   there is nothing more to fill in. Jira's also serves Confluence when the token has its scopes.
2. `github` in `agent.yaml` is the connection the job's project names for GitHub, else `github_default`.
3. A GitHub App connection gives the agent a token of its own, for the job's repository only, that only reads, with
   what the App was granted of contents, issues, pull requests and metadata. A tool that writes cannot be named for it.
4. A personal token is used as it is: GitHub cannot narrow it.
5. The GitHub tools tell the model the job's repository, which its input does not say.
6. GitHub Enterprise is not supported: the hosted server is github.com's. An `mcp` connection can name another.

## Consequences

- With a GitHub App, an issue's text cannot make an agent read another private repository, or change anything.
- With a personal token, or a Jira account, it can reach all they can. Settings says so.
- An agent cannot write to GitHub through a GitHub App connection.
- `mfactory-cli eval` cannot use a `github_app` connection, only a `github` one.

## Alternatives

- **Run GitHub's MCP server beside the platform.** Not needed: the hosted one takes a GitHub App's token.
- **Give the App's usual installation token.** It reaches every repository the App is installed on, and may write.
