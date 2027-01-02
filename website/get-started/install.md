# Install

The platform is an image, `ghcr.io/danielsmag/mfactory`, run by a compose file that each GitHub release attaches. The folder you run it in is the **home repository**: `platform.toml` and `projects/`, the GitHub repositories it follows. Keep it in git.

It needs Docker with Compose.

## Start a home

In a new, empty folder:

```bash
mkdir my-home && cd my-home
curl -LfO https://github.com/danielsmag/modular-factory-platform/releases/latest/download/docker-compose.yaml
echo "MFACTORY_UID=$(id -u)" > .env
echo "MFACTORY_FERNET_KEY=$(openssl rand -base64 32 | tr '+/' '-_')" >> .env
echo "MFACTORY_SANDBOX_TOKEN=$(openssl rand -hex 32)" >> .env
docker compose up -d        # http://127.0.0.1:4747
```

::: warning Keep the Fernet key
`MFACTORY_FERNET_KEY` decrypts saved connections. A new key loses them. Keep a copy somewhere safe. Never run the `.env` lines over an existing `.env`.
:::

The first `up` writes the starter `platform.toml`, `projects/` and `.gitignore` (the `mfactory-init` service). `.env` holds the secrets, and git ignores it. The top of `docker-compose.yaml` lists what else it can set.

The page asks you to sign in. The user is `admin`. The first `up` writes its password to `.env` as `MFACTORY_ADMIN_PASSWORD`. `[auth] login = false` in `platform.toml` turns sign-in off.

Only this machine can open the page. For a team, see [Access from other machines](/operations/remote-access).

## SDK and CLI

Pipe and project files import `mfactory.sdk`, as DAG files import `airflow.sdk`. The image has it. Install it where your editor and tests run:

::: code-group

```bash [pip]
pip install mfactory-sdk
```

```bash [uv]
uv add mfactory-sdk
```

:::

Python 3.12 or newer.

Agents are tested and deployed from your own machine with `mfactory-cli`. It is not in the image or the compose file.

```bash
pip install mfactory-cli
cd my-home
export ANTHROPIC_API_KEY=...              # eval calls the agent's model
mfactory-cli eval reviewer
mfactory-cli agents deploy reviewer
```

It reaches the platform at `http://127.0.0.1:4747`. Set `MFACTORY_API_URL` if you changed `MFACTORY_PORT`. Install the version the platform runs (`pip install mfactory-cli==X.Y.Z`). See [CLI](/reference/cli).

## MCP

To use the platform from Claude Code, add its MCP tools. Cursor and Codex take the same URL:

```bash
# the token is made on the page: your name at the top right, API tokens
claude mcp add --transport http mfactory http://127.0.0.1:4747/mcp --header "Authorization: Bearer mfp_..."
```

See [MCP and skills](/guides/mcp-and-skills).

## Next

- Follow a repository: [Projects](/concepts/projects)
- Add GitHub and a model key: [Connections](/concepts/connections)
- Start work: [First job](/get-started/first-job)
