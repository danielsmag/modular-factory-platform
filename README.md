# modular-factory-platform

mfactory is a platform for running agent pipelines: one core
library and the ways in to it — MCP tools, workers, an API and a web frontend. It runs in Docker,
as Airflow does.

Documentation: [danielsmag.github.io/modular-factory-platform](https://danielsmag.github.io/modular-factory-platform/).

> **Status: skeleton.** The frontend, a first core library, a first API and read-only MCP tools are
> here. Jobs can be created and moved through the API, and a worker runs the deployed agents of their
> steps ([docs/jobs-plan.md](docs/jobs-plan.md)). The Jobs page makes a job and answers a person's step, and
> the MCP tools list jobs and report an outcome. The scheduler turns open GitHub issues with a label (`factory`)
> into jobs, each with a key such as `MF-57` ([ADR 0002](docs/adr/0002-issue-jobs.md), [ADR 0029](docs/adr/0029-job-keys.md)), and comments on the issue
> when the job needs a person or ends ([ADR 0003](docs/adr/0003-issue-comments.md)), labels the issue with where its job is (`mfactory: spec`), and takes the author's reply as the
> answer ([ADR 0004](docs/adr/0004-issue-answers.md)).

## Install

The platform is an image, `ghcr.io/danielsmag/mfactory`, run by a compose file that each GitHub
release attaches, as Airflow's is. The folder you run it in is the home repository: `platform.toml`
and `projects/`, the GitHub repositories it follows. Keep it in git. A project may name its own connections,
`connections: {github: github_acme}`, in place of the default ids ([ADR 0018](docs/adr/0018-no-bundles.md)).

```bash
mkdir my-home && cd my-home
curl -LfO https://github.com/danielsmag/modular-factory-platform/releases/latest/download/docker-compose.yaml
echo "MFACTORY_UID=$(id -u)" > .env
echo "MFACTORY_FERNET_KEY=$(openssl rand -base64 32 | tr '+/' '-_')" >> .env
echo "MFACTORY_SANDBOX_TOKEN=$(openssl rand -hex 32)" >> .env
docker compose up -d        # http://127.0.0.1:4747
```

The page asks you to sign in: the user is `admin`, and the first `up` writes its password to `.env` as
`MFACTORY_ADMIN_PASSWORD` (`[auth] login = false` in `platform.toml` turns sign-in off).

The first `up` writes the starter `platform.toml`, `projects/` and `.gitignore` (the `mfactory-init`
service). `.env` holds the secrets, and git ignores it; the top of `docker-compose.yaml` lists what
else it can set. To upgrade, download the newer release's compose file and run `docker compose up -d`.

Pipe and project files import `mfactory.sdk`, as DAG files import `airflow.sdk`. The image has it;
install it where your editor and tests run with `pip install mfactory-sdk` (Python 3.12 or newer).

Agents are tested and deployed from your own machine with `mfactory-cli`, which you install with pip
where you edit the home repository. It is not in the image or the compose file.

```bash
pip install mfactory-cli                  # Python 3.12 or newer; or run it with `uvx mfactory-cli`
cd my-home
export ANTHROPIC_API_KEY=...              # `eval` calls the agent's model
mfactory-cli eval reviewer                # run an agent's eval cases
mfactory-cli agents deploy reviewer       # run them, then deploy the agent to the running platform
```

It reaches the platform at `http://127.0.0.1:4747`; set `MFACTORY_API_URL` if you changed
`MFACTORY_PORT`. Install the version the platform runs (`pip install mfactory-cli==X.Y.Z`): see
[`packages/cli/README.md`](packages/cli/README.md).

The long form of install, first job, pipes, agents, CLI, MCP and operations is on the
[documentation site](https://danielsmag.github.io/modular-factory-platform/).

To use the platform from Claude Code, add its MCP tools (Cursor and Codex take the same URL):

```bash
# the token is made on the page: your name at the top right, API tokens
claude mcp add --transport http mfactory http://127.0.0.1:4747/mcp --header "Authorization: Bearer mfp_..."
```

### Publishing (maintainers)

The release workflow pushes the image to ghcr.io with the workflow's own token. The first push
makes a private package: make it public once (GitHub → Packages → mfactory → Package settings).

Its `pypi` job uploads two projects with PyPI trusted publishing, so no token is stored: `mfactory-sdk`
and `mfactory-cli`. Both get the release's version. For now the CLI's wheel carries `mfactory-core` and
`mfactory-agents` inside it, built by `scripts/bundle_cli.py`, so those two are not published, and the
wheel depends on the SDK at exactly that version. On pypi.org (Account → Publishing → *Add a new
pending publisher*), once per project: owner `danielsmag`, repository `modular-factory-platform`,
workflow `release.yml`, and the environment `pypi-sdk` or `pypi-cli`. GitHub creates each environment
the first time the workflow uses it. A project whose publisher is not set up fails its own leg of the
job; the image and the GitHub release are not affected, and a rerun uploads it later.

## Layout

| Folder | What it holds |
| --- | --- |
| `packages/core` | Settings, the dashboard's read models, pipes, and jobs (the engine and the job store); contracts and rules, python steps later |
| `packages/api` | FastAPI: the dashboard's routes and `/api/v1` (agents, connections, jobs) now; live updates, webhooks, login and roles later |
| `packages/connections` | Connections: typed credentials, encrypted in PostgreSQL or in AWS Secrets Manager |
| `packages/mcp` | The factory as MCP tools, served by the API at `/mcp`: projects, pipes, files, jobs and job desks now (`create_desk`, `create_job` and `report_outcome` are its write tools) |
| `packages/agents` | Agents: the defaults the app ships, the ones a home adds or extends, and their evals |
| `packages/worker` | `mfactory-worker`: runs the deployed agent of each job step with LangGraph; the default `build` agent works on the repository in the sandbox, commits and opens a pull request, and the `checks` step waits for its CI and runs the project's commands. A compose service, in the image |
| `packages/scheduler` | `mfactory-scheduler`: turns open GitHub issues with a label into jobs. A compose service, in the image |
| `packages/sandbox` | `mfactory-sandbox`: workspaces where a job's build and checks run the repository's code, with no secret of the platform's ([ADR 0005](docs/adr/0005-executors.md)). A compose service, in its own image (`sandbox/Dockerfile`) |
| `packages/cli` | `mfactory-cli`: list agents, run their evals and deploy them. Installed with pip, not in the image |
| `web` | The frontend (see below) |
| `plugin` | The Claude Code plugin |
| `deploy` | The home's `docker-compose.yaml` (the image is the root `Dockerfile`; the sandbox's is `sandbox/Dockerfile`) |
| `docs` | Architecture notes |
| `website` | User documentation, published on GitHub Pages |
| `tests` | Tests for every package |

The steps that need a checkout are being given executors in the worker, which runs their code in the sandbox ([ADR 0005](docs/adr/0005-executors.md)). `build` is done: the default agent makes the change in a workspace, commits it to `factory/<project>-<number>` and opens a draft pull request. Checks are too: the repository's CI, and commands the project lists ([ADR 0049](docs/adr/0049-checks-run-on-their-own.md)). Merge and verify follow; see [docs/components-plan.md](docs/components-plan.md).

## The frontend

`web/` is the dashboard, on React, TypeScript and Vite.

- `src/App.tsx`, `src/components/`: the page shell (sidebar, top bar, footer) as React components.
- `src/legacy/dashboard.ts`: the router, the page's refresh and the Trackers board, as an imperative renderer (`// @ts-nocheck`).
  It is being replaced view by view with components; `App` mounts it once the shell is in the page.
- `src/views/`: the views already written as typed modules, which `dashboard.ts` calls: Projects, Pipelines,
  Settings → Connections, and Agents and Evals (`agent-data.ts` reads `/api/v1/agents` and `/api/v1/evals`).
- `src/lib/`: `dom.ts` (typed `el`/`svg` helpers), `markdown.ts`, `dag.ts`, `code.ts`, `api.ts`, `format.ts`.
- `src/styles/dashboard.css`: the stylesheet.

The page needs a server that answers the dashboard's GET routes (`/projects.json`, `/queue.json`,
`/planner.json`, `/projects/<p>/…`).
`packages/api` answers the first three (empty for now). To use another server with the same routes,
point the frontend at it through `API_URL`.

```bash
# The image, run against a scratch home: see deploy/README.md
docker build -t mfactory:dev .

# API and the built page in one process: http://127.0.0.1:4747 (see packages/api/README.md)
uv sync --all-packages && (cd web && npm install && npm run build)
MFACTORY_HOME=~/my-home MFACTORY_API_WEB_DIR=web/dist uv run mfactory-api

# Development: http://127.0.0.1:5173, routes forwarded to API_URL (default http://127.0.0.1:4747)
cd web && npm install
API_URL=http://127.0.0.1:4747 npm run dev
```

## Plans

- [`docs/components-plan.md`](docs/components-plan.md): every component, its state and the decisions it needs

## Development

[CONTRIBUTING.md](CONTRIBUTING.md) has the setup and the steps of a change, and [AGENTS.md](AGENTS.md) the rules that
people and coding agents follow. In short:

- Work on a branch named `<type>/<topic>` (`feat/…`, `fix/…`, `chore/…`, `docs/…` …) and open a pull
  request into `master`. CI rejects other branch names.
- `make install` (`uv sync --all-packages`) sets up `.venv` for every package and the dev tools; `make check` runs what CI runs: ruff and pytest.
- The Python packages form a uv workspace (root `pyproject.toml`, one `uv.lock`). A package joins by getting a `pyproject.toml` and a line in `[tool.uv.workspace] members`; depend on a sibling with `[tool.uv.sources] name = { workspace = true }`.
- The pull request title carries a conventional prefix (`feat:`, `fix:`, `chore:` …); it names the change and
  releases nothing. Every merge gets a plain git tag, `build-X.Y.Z-N`, once CI passes on it. A merge releases only when it raises `VERSION`: once CI passes on `master` and `VERSION`
  names a version with no tag, the release workflow tags `vX.Y.Z` and publishes the release, the images and the
  wheels. To release, open a pull request that changes `VERSION` alone (`chore: release 0.37.0.`).
  `.claude/skills/open-pr/SKILL.md` has the details.

## Licence

GPL-3.0-only. See `LICENSE` and `NOTICE`.
