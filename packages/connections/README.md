# connections

Named, typed credentials the platform uses, as Airflow's connections: GitHub, Jira, Slack, the Claude
API, and any HTTP service. Kept encrypted in PostgreSQL, in AWS Secrets Manager, or in environment
variables.

Status: started. Managed from the CLI, or in the web under Settings → Connections.

| Folder | What it holds |
| --- | --- |
| `base.py` | `Connection`, the base class: fields, which are secret, masking, `test()`. |
| `types/` | One subclass per type: `github`, `github_app`, `http`, `jira`, `anthropic`, `llm`, `mcp`, `slack`, `a2a`, `agentcore`. |
| `stores/base.py` | `ConnectionStore`, the base class for where connections are kept. |
| `stores/` | `env` (read-only), `postgres` (encrypted with Fernet), `aws` (Secrets Manager). |
| `service.py` | `Connections`: lookup across stores in order, save, delete, test. |
| `github_app.py` | `GitHubAppTokens`: signs in as a GitHub App and keeps an installation token per repository owner. |
| `github_token.py` | `GitHubConnectionTokens`: the token for a repository from `github_default`, whichever type it is. |
| `a2a.py` | `A2AClient`: the calls to an agent that runs elsewhere, on `a2a-sdk`. |
| `remote_address.py` | Where such an agent is and how to sign in, from an `a2a` or an `agentcore` connection. |
| `agentcore.py` | The address of an Amazon Bedrock AgentCore runtime, its AWS signature and its sessions. |
| `model_keys.py` | `ModelKeys`: the API key for an agent's model: its `key` connection, else `<provider>_default`, else the environment. |

The `llm` type (`provider`, `api_key`, `base_url`) covers OpenAI and any OpenAI-compatible endpoint: a gateway, or a local
model. An agent's `model` is `provider:model`; the key for it is the connection the agent names with `key: <id>`, else the
one named `<provider>_default` (`anthropic_default`, `openai_default`: an `llm` connection, or an `anthropic` one for
Anthropic), else `ANTHROPIC_API_KEY` or `OPENAI_API_KEY`. An agent that names a connection that is missing, or is for
another provider, is refused: it never quietly runs on another key.

A subclass with a `conn_type` (a type) or a `kind` (a store) registers itself when defined, so a new
type or store is one new module. Import it from `types/__init__.py` or `stores/__init__.py`.

## Settings

In the home repository's `platform.toml`:

```toml
[connections]
stores = ["env", "aws", "postgres"]   # lookup order: the first store with the id wins
default = "postgres"                  # where a new connection is saved
aws_region = ""                       # default: the AWS chain
aws_prefix = "mfactory/connections/"  # secret name prefix
```

Secrets stay in the environment, never in `platform.toml`:

| Variable | For |
| --- | --- |
| `MFACTORY_DATABASE_URL` | the postgres store: `postgresql://user:password@host:5432/db` |
| `MFACTORY_FERNET_KEY` | the postgres store's key; several, comma-separated, to rotate (the first encrypts) |
| `MFACTORY_CONN_<ID>` | one connection as JSON: `{"conn_type": "github", "token": "..."}` |
| `AWS_PROFILE`, `AWS_REGION`, … | the aws store, and `agentcore` connections without an access key, through the usual AWS chain. Needs the `aws` extra (`boto3`); the image has it |

`deploy/docker-compose.yaml` has a `postgres` service (PostgreSQL 19).

The table is an Alembic revision in `mfactory_core.db` (`packages/core`). `mfactory-init`, the
compose file's init service, applies it before the API starts; the store also applies it on first use.

A new `MFACTORY_FERNET_KEY`:

```bash
openssl rand -base64 32 | tr '+/' '-_'
```

## Web and API

Settings → Connections (`#/config/connections`, also in the Settings hover menu) lists, adds, edits, deletes and tests connections
through `/api/v1/connections`. Secret values never reach the page: answers mask them as `***`, and an
edit that leaves a secret empty sends `***`, which keeps the stored value. Writes need the header
`X-Requested-By: mfactory`, so another site cannot make a browser write here.

## Tools for agents

`github`, `github_app` and `jira` connections can be named by an agent as they are. For any other system, an `mcp`
connection is its MCP server: its URL, a token sent as a bearer token, and any extra headers. An agent
that names it in `agent.yaml` may use its tools ([packages/agents](../agents/README.md#using-other-systems)). Test signs
in and lists them, saying which are read-only.

An `a2a` connection is an agent that runs elsewhere: its URL, a token and any extra headers. It is not a tool: an agent's
folder names it with `a2a` ([packages/agents](../agents/README.md#an-agent-that-runs-elsewhere)). Test reads its card.

An `agentcore` connection is such an agent on Amazon Bedrock AgentCore Runtime. It takes the runtime's ARN, and signs in
with the access key given, or with the platform's own AWS credentials when there is none. The runtime must use the A2A
protocol and AWS (IAM) sign-in; one that takes JWTs is not supported yet. The credentials need two actions on the runtime:
`bedrock-agentcore:InvokeAgentRuntime` and `bedrock-agentcore:GetAgentCard`. Both the worker and the API (for Test and
the agent's page) sign in. Anyone who can edit connections can call every runtime the platform's own credentials may
call, so allow only the ones you mean.

## In your code

An agent's `tools.py` reads any connection by id, as `airflow.sdk.Connection.get` does:

```python
from mfactory.sdk import Connection

jira = Connection.get("jira_default")
token = jira.value("token")
```

In the worker, `SdkConnections` looks it up in the configured stores at each call. Elsewhere (`mfactory-cli eval`,
your own tests) the SDK reads `MFACTORY_CONN_<ID>`, the same JSON as the `env` store.

The platform reads followed GitHub repositories with the `github_default` connection when there is
one, looked up before each request, so a change in the web applies at once. Without it, the token
comes from `MFACTORY_GITHUB_TOKEN`, `GITHUB_TOKEN` or `gh auth token`.

The Board's Jira block and the jobs made from Jira tickets use `jira_default`: a Jira Cloud site, an account's email and its
API token. The account needs *Browse projects* on each Jira project it reads, and *Add comments* and *Edit issues* (for the
status label) on those whose tickets become jobs. To move tickets (`[jira.move]` in `platform.toml`) it needs *Transition issues* too.
Every ticket with the label that the account sees becomes a job, so give it only the Jira projects it needs, or set
`[jira] enabled = false`.

`github_default` is a `github` connection (a token) or a `github_app` connection. Some organizations
allow GitHub Apps but not personal tokens; the App signs in as itself, and what it does shows as
`<app>[bot]`. Once, in GitHub: Organization settings (or, for a personal account, your own Settings) →
Developer settings → GitHub Apps → New. Turn webhooks off. Give it these repository permissions:

| Permission | Used by |
| --- | --- |
| **Metadata: read** | everything (GitHub sets it) |
| **Contents: read and write** | read: following a home; write: the worker's `build` agent commits to `factory/MF-<id>` |
| **Pull requests: read and write** | the worker's `build` agent opens a draft pull request and reads its state |
| **Issues: read and write** | the scheduler reads labelled issues and comments on them |
| **Checks: read**, **Commit statuses: read** | the worker's `checks` step, with `ci: wait` |
| **Actions: read** | optional: gives the next agent the log of a check that failed |
| **Workflows: read and write** | only for a `build` that changes `.github/workflows/` |

Read alone on Contents, with no Pull requests, is enough to follow a home and take issues, but a `build` step
then waits with GitHub's refusal as its reason. Generate a
private key (a `.pem` file) and install the App on the repositories to follow. Then add a `github_app`
connection with the App ID and the whole text of the `.pem`; its Test button lists where the App is
installed. An App has one installation per owner, so the platform finds the installation of each
repository's owner and asks GitHub for its token, which lasts an hour and is renewed five minutes
before it ends. For an environment variable, write the key's new lines as `\n`.
