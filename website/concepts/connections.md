# Connections

Connections are named, typed credentials the platform uses, as Airflow's connections: GitHub, Jira, a model API, MCP, A2A. They are kept encrypted in PostgreSQL, in AWS Secrets Manager, or in environment variables.

Manage them in the web under **Settings → Connections**. Secret values never reach the page: answers mask them as `***`.

## Types

| Type | For |
| --- | --- |
| `github` | a token |
| `github_app` | a GitHub App, when the organization allows Apps but not personal tokens |
| `jira` | Jira Cloud: site, email, API token |
| `anthropic` | the Claude API |
| `llm` | OpenAI and any OpenAI-compatible endpoint: `provider`, `api_key`, `base_url` |
| `mcp` | another system's MCP server |
| `a2a` | an agent that runs elsewhere |
| `agentcore` | such an agent on Amazon Bedrock AgentCore Runtime |
| `http`, `slack` | HTTP and Slack |

## Default ids

The platform looks up well-known ids:

- `github_default` — follow repositories, issues, and the worker's `build`
- `jira_default` — labelled tickets and the Board
- `anthropic_default`, `openai_default` — model keys for agents

A project may name other ids in `connections:`.

## Stores

In `platform.toml`:

```toml
[connections]
stores = ["env", "postgres"]   # lookup order: the first store with the id wins
default = "postgres"           # where a new connection is saved
```

`MFACTORY_FERNET_KEY` encrypts the postgres store. Losing it loses the saved connections.

## GitHub App permissions

| Permission | Used by |
| --- | --- |
| Metadata: read | everything |
| Contents: read and write | follow a home; `build` commits |
| Pull requests: read and write | `build` opens a draft pull request |
| Issues: read and write | the scheduler |
| Checks: read, Commit statuses: read | a `checks` step with `ci: wait` |
| Actions: read | optional: the log of a failed check, for the next agent |
| Workflows: read and write | only for a `build` that changes `.github/workflows/` |

Read alone on Contents, with no Pull requests, is enough to follow a home and take issues, but a `build` step then waits with GitHub's refusal as its reason.

## Next

- [Secrets](/operations/secrets)
- [GitHub and Jira](/guides/github-and-jira)
