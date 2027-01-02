# deploy

`docker-compose.yaml` runs the platform for one home repository, as Airflow's compose file does.
Each release attaches it with its version filled in, so users download it rather than copy it
from here. The image it runs is built from the repository's root `Dockerfile` and pushed to
`ghcr.io/danielsmag/mfactory:<version>` by the release workflow.

| Service | What it does |
| --- | --- |
| `postgres` | The platform database: saved connections, agents and eval runs, jobs. Not published on the host. |
| `mfactory-init` | Writes the home's missing starter files and migrates the database, then exits. |
| `mfactory-api` | The API and the web page on one port, `127.0.0.1:${MFACTORY_PORT:-4747}`. Starts after `mfactory-init` succeeds. |
| `mfactory-https` | Caddy, which serves `https://MFACTORY_DOMAIN` to other machines on ports 80 and 443. Only with `COMPOSE_PROFILES=https` ([ADR 0044](../docs/adr/0044-https-for-other-machines.md), [guide](../website/operations/remote-access.md)). |
| `mfactory-worker` | Runs the deployed agent of each job step ([packages/worker](../packages/worker/README.md)), and the default `build` agent, which works on the project's files in the sandbox, commits to `factory/<project>-<number>` and opens a draft pull request. It needs a model key (`ANTHROPIC_API_KEY` in `.env`, or an `anthropic_default` or `openai_default` connection in Settings), and for `build` the `github_default` connection with Contents: read and write and Pull requests: read and write (and Workflows: write to change `.github/workflows/`). Without them a job waits at its agent step, with the reason on the job. Each worker runs one step at a time; `MFACTORY_WORKERS` says how many there are (default 2). |
| `mfactory-sandbox` | Where a build or a check runs a repository's code ([packages/sandbox](../packages/sandbox/README.md)). It holds no secret but its own token (`MFACTORY_SANDBOX_TOKEN` in `.env`), is on a network the database is not on, and gets its own image, `ghcr.io/danielsmag/mfactory-sandbox:<version>` (`sandbox/Dockerfile`). `MFACTORY_SANDBOX_IMAGE` picks another, such as one built `FROM` it with more tools. All builds and checks share its memory and CPUs, `MFACTORY_SANDBOX_MEMORY` (default `6g`) and `MFACTORY_SANDBOX_CPUS` (default 4). The worker is the one service on both networks. |
| `mfactory-egress` | The sandbox's only way to the internet: an HTTPS proxy to PyPI, npm and the hosts in `MFACTORY_SANDBOX_EXTRA_HOSTS`, such as `github.com,*.example.com` ([ADR 0034](../docs/adr/0034-sandbox-egress.md)). It holds no secret. |
| `mfactory-scheduler` | Turns open GitHub issues labelled `factory` (and Jira tickets with that label, once there is a `jira_default` connection) into jobs, comments on the issue when its job needs a person or ends, and takes the author's reply as the answer, every `[refresh] seconds` ([packages/scheduler](../packages/scheduler/README.md)). One copy does the work; a second waits for it. Uses the `github_default` connection, which needs Issues: read and write. |

Backing a home up and restoring it: [website/operations/backup.md](../website/operations/backup.md).

Try a checkout's image in a scratch home:

```bash
make image                     # docker build -t mfactory:dev .
make sandbox-image             # docker build -f sandbox/Dockerfile -t mfactory-sandbox:dev .
mkdir -p /tmp/home && cd /tmp/home
echo "MFACTORY_UID=$(id -u)" > .env
echo "MFACTORY_FERNET_KEY=$(openssl rand -base64 32 | tr '+/' '-_')" >> .env
echo "MFACTORY_SANDBOX_TOKEN=$(openssl rand -hex 32)" >> .env
echo "MFACTORY_IMAGE=mfactory:dev" >> .env
echo "MFACTORY_SANDBOX_IMAGE=mfactory-sandbox:dev" >> .env
docker compose -f <repo>/deploy/docker-compose.yaml --project-directory . up -d
```

For frontend work, Vite's dev server (`cd web && npm run dev`) is quicker than rebuilding the image.
