# Sandbox

`mfactory-sandbox` is where a job's `build` and checks run the repository's code. It runs in its own image, on a network the database is not on.

Its one secret is `MFACTORY_SANDBOX_TOKEN`. It holds no database URL, no connections key, no GitHub token and no model key, so code a pull request brings can read nothing of those.

The worker is its only client, and the one service on both networks. The model loop stays in the worker. The worker sends each tool call to the sandbox.

## Isolation

- A Unix user per workspace, with limits on CPU, memory, processes and file size
- Paths cannot leave the workspace
- A command out of time is killed with its whole process group
- The container: read-only root, capabilities dropped but the ones it needs, memory, CPU and process limits

It is a Unix-user boundary, not a VM.

## Network access

The sandbox has no route to the internet. Its only way out is `mfactory-egress`, an HTTPS proxy that allows these registries:

- PyPI: `pypi.org`, `files.pythonhosted.org`
- npm and Yarn: `registry.npmjs.org`, `registry.yarnpkg.com`

A build that downloads from anywhere else fails until you allow the host. That includes GitHub releases, `git+https` dependencies and browsers for tests. Add hosts in `.env`, with commas between them, then run `docker compose up -d`:

```bash
MFACTORY_SANDBOX_EXTRA_HOSTS=github.com,*.example.com
```

`example.com` is that host only, `*.example.com` is every host below it, and `*` is every public host.

To see what was refused:

```bash
docker compose logs mfactory-egress
```

Only HTTPS on port 443 works, and only to public addresses. Plain `http`, `ssh` and a registry on a private network do not.

::: warning What this does not stop
The proxy sees which host a command reaches, not what it sends. Code in the sandbox can still send data to a host you allow, so keep the list short.
:::

## Memory and CPUs

All builds and checks share the sandbox's limits. Change them in `.env`:

```bash
MFACTORY_SANDBOX_MEMORY=12g    # default 6g
MFACTORY_SANDBOX_CPUS=8        # default 4
```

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
