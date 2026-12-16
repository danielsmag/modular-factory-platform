# deploy

`docker-compose.yaml` runs the platform for one home repository, as Airflow's compose file does.
Each release attaches it with its version filled in, so users download it rather than copy it
from here. The platform image is built from the repository's root `Dockerfile` and pushed to
`ghcr.io/danielsmag/mfactory:<version>` by the release workflow; the web page has its own,
`ghcr.io/danielsmag/mfactory-web:<version>` (`web/Dockerfile`).

| Service | What it does |
| --- | --- |
| `postgres` | The platform database: saved connections, agents and eval runs, jobs. Not published on the host. |
| `mfactory-init` | Writes the home's missing starter files and migrates the database, then exits. |
| `mfactory-api` | The API and its MCP tools, on the platform network only. Starts after `mfactory-init` succeeds. |
| `mfactory-web` | The web page (nginx), and the one port on this machine, `127.0.0.1:${MFACTORY_PORT:-4747}`. It forwards `/api`, `/mcp` and the page's other API routes to `mfactory-api`, so the browser, `claude mcp add` and mfactory-cli use one address. Its image is `ghcr.io/danielsmag/mfactory-web:<version>`; `MFACTORY_WEB_IMAGE` picks another. |
| `mfactory-worker` | Runs the deployed agent of each job step ([packages/worker](../packages/worker/README.md)), and the default `build` agent, which works on the project's files in the sandbox, commits to `factory/<project>-<number>` and opens a draft pull request. It needs a model key (`ANTHROPIC_API_KEY` in `.env`, or an `anthropic_default` or `openai_default` connection in Settings), and for `build` the `github_default` connection with Contents: read and write and Pull requests: read and write (and Workflows: write to change `.github/workflows/`). Without them a job waits at its agent step, with the reason on the job. `--scale mfactory-worker=2` runs two. |
| `mfactory-sandbox` | Where a build or a check runs a repository's code ([packages/sandbox](../packages/sandbox/README.md)). It holds no secret but its own token (`MFACTORY_SANDBOX_TOKEN` in `.env`), is on a network the database is not on, and gets its own image, `ghcr.io/danielsmag/mfactory-sandbox:<version>` (`sandbox/Dockerfile`). `MFACTORY_SANDBOX_IMAGE` picks another, such as one built `FROM` it with more tools. The worker is the one service on both networks. |
| `mfactory-scheduler` | Turns open issues labelled `factory` into jobs, comments on the issue when its job needs a person or ends, and takes the author's reply as the answer, every `[refresh] seconds` ([packages/scheduler](../packages/scheduler/README.md)). One copy does the work; a second waits for it. Uses the `github_default` connection, which needs Issues: read and write. |

Try a checkout's image in a scratch home:

```bash
make image                     # docker build -t mfactory:dev .
make sandbox-image             # docker build -f sandbox/Dockerfile -t mfactory-sandbox:dev .
make web-image                 # docker build -f web/Dockerfile -t mfactory-web:dev .
mkdir -p /tmp/home && cd /tmp/home
echo "MFACTORY_UID=$(id -u)" > .env
echo "MFACTORY_FERNET_KEY=$(openssl rand -base64 32 | tr '+/' '-_')" >> .env
echo "MFACTORY_SANDBOX_TOKEN=$(openssl rand -hex 32)" >> .env
echo "MFACTORY_IMAGE=mfactory:dev" >> .env
echo "MFACTORY_SANDBOX_IMAGE=mfactory-sandbox:dev" >> .env
echo "MFACTORY_WEB_IMAGE=mfactory-web:dev" >> .env
docker compose -f <repo>/deploy/docker-compose.yaml --project-directory . up -d
```

For frontend work, Vite's dev server (`cd web && npm run dev`) is quicker than rebuilding the image.
