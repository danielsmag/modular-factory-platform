# Secrets

No secret goes in `platform.toml`, `projects/`, `agents/` or `policies/`. Those folders are meant for git.

## `.env`

The compose file reads `.env` in the home. Git ignores it.

| Secret | Role |
| --- | --- |
| `MFACTORY_FERNET_KEY` | decrypts saved connections |
| `MFACTORY_SANDBOX_TOKEN` | worker to sandbox |
| `MFACTORY_ADMIN_PASSWORD` | first sign-in |
| `MFACTORY_GITHUB_TOKEN` | optional, when there is no `github_default` |
| `ANTHROPIC_API_KEY`, `OPENAI_API_KEY` | optional model keys |
| `POSTGRES_PASSWORD` | database |

::: warning Fernet key
Losing `MFACTORY_FERNET_KEY` loses saved connections. Changing it makes them unreadable. Keep a copy, with the [backup](/operations/backup) of the database. Never run the install `.env` lines over an existing `.env`.
:::

Make a key:

```bash
openssl rand -base64 32 | tr '+/' '-_'
```

Several keys, comma-separated, rotate: the first encrypts.

## Connections

Prefer Settings → Connections over tokens in `.env`. Values are encrypted in PostgreSQL, or kept in AWS Secrets Manager, or read from `MFACTORY_CONN_<ID>`.

The page never shows a secret. An edit that leaves a secret empty keeps the stored value.

## Sandbox

The sandbox holds only `MFACTORY_SANDBOX_TOKEN`. Repository code that runs there cannot read the database, connections, GitHub or the model key.

## CLI

`mfactory-cli` does not read `.env`. Export the model key in your shell for `eval` and `deploy`.

## Model keys

An agent's key is looked up when a run starts: `key:` connection, else `<provider>_default`, else the environment. A missing key makes the step wait, with the reason on the job.

## Next

- [Connections](/concepts/connections)
- [Environment variables](/reference/environment)
- [Install](/get-started/install)
