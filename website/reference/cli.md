# CLI

`mfactory-cli` is the command line for agents. Install it with pip on the machine where you edit the home repository. It is not in the platform's image or its compose file.

::: code-group

```bash [pip]
pip install mfactory-cli                # Python 3.12 or newer
```

```bash [uv]
uvx mfactory-cli agents list
```

:::

Run it in the home repository's folder. It finds the home as the platform does: `MFACTORY_HOME`, else the nearest folder upward with `platform.toml`.

## Agents and evals

```bash
mfactory-cli agents list              # the default agents and the home's, with problems
mfactory-cli agents show reviewer     # the agent after extends is merged
mfactory-cli eval reviewer            # run one agent's eval cases
mfactory-cli eval --changed           # only agents whose folder has uncommitted git changes
mfactory-cli eval                     # every agent that has cases
mfactory-cli agents deploy reviewer   # run its evals, then deploy it if they pass
mfactory-cli agents deploy reviewer --skip-evals
```

It exits 1 when an agent is under its `pass_rate`, when an agent asked for has problems or no cases, and, for a plain `eval`, when some agent has problems, so it works as a CI step. `agents list` exits 1 while there are problems.

## Skills

```bash
mfactory-cli skills install
mfactory-cli skills install --tool claude --user
mfactory-cli skills install --tool cursor --tool codex --home
mfactory-cli skills update
```

| `--tool` | Folder |
| --- | --- |
| `claude` | `.claude/skills` |
| `cursor` | `.cursor/skills`. None of its own when `claude` is chosen too |
| `codex` | `.agents/skills` |

See [MCP and skills](/guides/mcp-and-skills).

## Environment

| Variable | Default |
| --- | --- |
| `MFACTORY_HOME` | the nearest folder upward from the current one that has `platform.toml` |
| `MFACTORY_API_URL` | `http://127.0.0.1:4747` |
| `MFACTORY_USERNAME`, `MFACTORY_PASSWORD` | The user `deploy` and `eval` sign in as, when sign-in is on |
| `ANTHROPIC_API_KEY` | none. `eval` and `agents deploy` call the agent's model with it. The CLI does not read the home's `.env` |

## Versions

Install the version the platform runs:

```bash
curl http://127.0.0.1:4747/api/v1/health
pip install mfactory-cli==X.Y.Z
```

Each release publishes `mfactory-sdk` and `mfactory-cli` at one version. The CLI's wheel carries `mfactory-core` and `mfactory-agents` inside it and depends on the SDK at exactly that version.
