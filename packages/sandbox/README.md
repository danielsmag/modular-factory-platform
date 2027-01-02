# sandbox

`mfactory-sandbox`, the compose file's sandbox service: workspaces where a job's `build` and checks run the
repository's code ([ADR 0005](../../docs/adr/0005-executors.md)). The standard library only, and no import of the
platform's packages: it runs in its own image (`sandbox/Dockerfile`), on a network the database is not on, and its one
secret is the token the worker sends (`MFACTORY_SANDBOX_TOKEN`). It holds no database URL, no connections key, no GitHub
token and no model key, so code a pull request brings can read nothing of those.

The worker is its only client (`mfactory_worker.sandbox_client`, `mfactory_worker.workspace`). The model loop stays in
the worker; the worker sends each tool call here.

## API

Every request but `/health` carries `Authorization: Bearer <token>`. Errors are JSON, `{"error": "..."}`.

| Request | What it does |
| --- | --- |
| `PUT /workspaces/{id}?hours=24` | Body: a `.tar.gz` of a repository (GitHub's tarball: its top folder is dropped). Makes the workspace, or replaces it. Its files, as unpacked, are kept as the **base** |
| `GET /workspaces/{id}/tree[?base=1]` | Each file's `path`, git `mode` and git blob id (`sha`), without `.git/` and what a `.gitignore` names. With `base`: as unpacked |
| `GET /workspaces/{id}/files?path=` | A file's bytes; a symlink gives its target |
| `PUT /workspaces/{id}/files?path=` | Makes or replaces a file, and the folders above it |
| `DELETE /workspaces/{id}/files?path=` | Deletes a file or a symlink; a folder is refused |
| `POST /workspaces/{id}/run` | `{"argv": [...]}` or `{"shell": "..."}`, `"timeout"` (seconds), `"output_kb"`. Gives `exit_code`, `timed_out`, `output` (the end of it) and `truncated` |
| `DELETE /workspaces/{id}` | Removes it and every process of its user. Nothing to remove is fine |

The worker finds what a build changed by comparing `tree` with `tree?base=1`, and commits it through GitHub's API.

## How code is kept apart

- **A Unix user per workspace.** Run as root (as the compose file does), each workspace gets a number from 100000 up, with
  no entry in `/etc/passwd`, who owns `repo/` and `home/` (mode 700) and runs its commands: `prlimit` for CPU,
  memory (address space), processes and file size, an empty environment but `HOME`, `TMPDIR`, `PATH`, `LANG` and `CI`, and
  no standard input. Another workspace's files, the sandbox's `.meta/` and its own process's environment are unreadable to it.
  Run by anyone else (the tests, a laptop), every workspace belongs to that one user and commands have no limits.
- **Paths cannot leave.** A path is opened one component at a time with `O_NOFOLLOW`, so a symlink left in a workspace
  sends neither a read nor a write anywhere else, even when it appears between two requests.
- **Timeouts are real.** A command out of time is killed with its whole process group, and every other process of its
  user. Deleting a workspace kills them all as well, background ones too.
- **The container does the rest** (`deploy/docker-compose.yaml`): a read-only root, every capability dropped but
  `SETUID`, `SETGID`, `CHOWN`, `DAC_OVERRIDE` and `KILL`, `no-new-privileges`, memory, CPU and process limits, and `tini` as
  process 1 to reap what a killed command leaves behind.

It is a Unix-user boundary, not a VM. A container or microVM per job is later work ([ADR 0005](../../docs/adr/0005-executors.md)).

## The way out

The sandbox's network has no route to the internet. `mfactory-egress` (`egress.py`), a second service, is an HTTPS proxy to
PyPI's and npm's registries and the hosts in `MFACTORY_SANDBOX_EXTRA_HOSTS`: `github.com,*.example.com`, or `*` for every
public host. It allows port 443 and public addresses only, and answers anything else with the reason, which it also logs
(`docker compose logs mfactory-egress`). Commands find it through `HTTPS_PROXY`, which the sandbox sets from
`MFACTORY_SANDBOX_PROXY`. It does not open the encryption, so it narrows where code can send things and does not close it
([ADR 0034](../../docs/adr/0034-sandbox-egress.md)).

## Running it

```bash
MFACTORY_SANDBOX_TOKEN=$(openssl rand -hex 32) mfactory-sandbox --root /tmp/workspaces --port 8790
```

`--host` (default `0.0.0.0`, for the container's own network), `--port` (8790) and `--root` (`/workspaces`). A janitor
removes workspaces nobody has used for as long as their `hours` (the worker passes `[sandbox] workspace_hours`).
