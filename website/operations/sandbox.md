# Sandbox

`mfactory-sandbox` is where a job's `build` and checks run the repository's code. It runs in its own image, on a network the database is not on.

Its one secret is `MFACTORY_SANDBOX_TOKEN`. It holds no database URL, no connections key, no GitHub token and no model key, so code a pull request brings can read nothing of those.

The worker is its only client, and the one service on both networks. The model loop stays in the worker. The worker sends each tool call to the sandbox.

## Isolation

- A Unix user per workspace, with limits on CPU, memory, processes and file size
- Paths cannot leave the workspace
- A command out of time is killed with its whole process group
- The container: read-only root, capabilities dropped but the ones it needs, memory, CPU and process limits

It is a Unix-user boundary, not a VM. The network is open, since installing packages needs it.

## Image

The release image is `ghcr.io/danielsmag/mfactory-sandbox`. For more tools, build `FROM` it and set `MFACTORY_SANDBOX_IMAGE`.

A hook's program must be in the sandbox image.

## Settings

```toml
[sandbox]
# url = "http://mfactory-sandbox:8790"
# command_timeout_seconds = 600
# output_kb = 64
# workspace_hours = 24
```

A janitor removes workspaces nobody has used for `workspace_hours`.

Without the sandbox token, a step whose agent has a workspace waits, with the reason on the job.

## Next

- [Compose services](/operations/compose)
- [Agents](/concepts/agents)
