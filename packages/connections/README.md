# connections

Named, typed credentials the platform uses, as Airflow's connections: GitHub, Jira, Slack, the Claude
API, and any HTTP service. Kept encrypted in PostgreSQL, in AWS Secrets Manager, or in environment
variables.

Status: started. Managed from the CLI, or in the web under Settings → Connections.

| Folder | What it holds |
| --- | --- |
| `base.py` | `Connection`, the base class: fields, which are secret, masking, `test()`. |
| `types/` | One subclass per type: `github`, `http`, `jira`, `anthropic`, `slack`. |
| `stores/base.py` | `ConnectionStore`, the base class for where connections are kept. |
| `stores/` | `env` (read-only), `postgres` (encrypted with Fernet), `aws` (Secrets Manager). |
| `service.py` | `Connections`: lookup across stores in order, save, delete, test. |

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
| `AWS_PROFILE`, `AWS_REGION`, … | the aws store, through the usual AWS chain. Needs `mfactory-connections[aws]` |

`deploy/docker-compose.yml` has a `postgres` service for local use (PostgreSQL 19).

The table is an Alembic revision in `mfactory_core.db` (`packages/core`). The store applies it
on first use. To apply it before that:

```bash
mfactory connections migrate
```

## CLI

```bash
mfactory connections generate-key                 # a new MFACTORY_FERNET_KEY
mfactory connections migrate                      # apply the Alembic schema
mfactory connections types                        # every type and its fields
mfactory connections add github_default --type github   # asks for the token, hidden
mfactory connections add jira_main --type jira --set url=https://acme.atlassian.net --set email=me@acme.io --store aws
mfactory connections list | get ID | test ID | delete ID
```

## Web and API

Settings → Connections (`#/config/connections`) lists, adds, edits, deletes and tests connections
through `/api/v1/connections`. Secret values never reach the page: answers mask them as `***`, and an
edit that leaves a secret empty sends `***`, which keeps the stored value. Writes need the header
`X-Requested-By: mfactory`, so another site cannot make a browser write here.

The platform reads followed GitHub repositories with the `github_default` connection when there is
one, looked up before each request, so a change in the web applies at once. Without it, the token
comes from `MFACTORY_GITHUB_TOKEN`, `GITHUB_TOKEN` or `gh auth token`.
