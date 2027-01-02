# Environment variables

Secrets and machine choices go in the home's `.env`. Git ignores it. The top of `docker-compose.yaml` lists the same set.

## Home `.env`

| Variable | For |
| --- | --- |
| `MFACTORY_UID` | the user that writes files in the home folder |
| `MFACTORY_FERNET_KEY` | encrypts saved connections. Losing it loses them |
| `MFACTORY_SANDBOX_TOKEN` | the password between the worker and the sandbox |
| `MFACTORY_ADMIN_PASSWORD` | the first user's password. `mfactory-init` writes one when this is empty |
| `MFACTORY_GITHUB_TOKEN` | reads private repositories when there is no `github_default` |
| `ANTHROPIC_API_KEY` | default agents, unless a connection holds the key |
| `OPENAI_API_KEY` | the same for a model from `openai` |
| `MFACTORY_PORT` | the port on this machine (default 4747) |
| `MFACTORY_IMAGE` | another platform image |
| `MFACTORY_SANDBOX_IMAGE` | another sandbox image |
| `MFACTORY_WORKERS` | how many workers run, each with one job step at a time (default 2) |
| `MFACTORY_SANDBOX_MEMORY` | the memory all builds and checks share (default `6g`) |
| `MFACTORY_SANDBOX_CPUS` | the CPUs all builds and checks share (default 4) |
| `MFACTORY_SANDBOX_EXTRA_HOSTS` | hosts the sandbox may reach besides the package registries, with commas between them. See [Network access](/operations/sandbox#network-access) |
| `POSTGRES_PASSWORD` | the database password (default `mfactory`; only these containers reach it) |
| `OTEL_EXPORTER_OTLP_*` | optional traces to an OTLP backend |

## Platform process

These are set by the compose file, or when you run a service from a checkout.

| Variable | Default |
| --- | --- |
| `MFACTORY_HOME` | the mounted home in Docker |
| `MFACTORY_DATABASE_URL` | unset. PostgreSQL |
| `MFACTORY_API_HOST` | `127.0.0.1` |
| `MFACTORY_API_PORT` | `4747` |
| `MFACTORY_API_ALLOWED_HOSTS` | `127.0.0.1,localhost` |
| `MFACTORY_CONN_<ID>` | one connection as JSON, for the `env` store |

`MFACTORY__SECTION__KEY` overrides `platform.toml`.

## CLI

See [CLI](/reference/cli). The CLI does not read the home's `.env`. Export `ANTHROPIC_API_KEY`, `MFACTORY_USERNAME` and `MFACTORY_PASSWORD` in your shell.

## Settings override example

```bash
MFACTORY__REFRESH__SECONDS=30
```
