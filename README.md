# modular-factory-platform

mfactory is a platform for running agent pipelines: one core
library and the ways in to it — a CLI, MCP tools, workers, an API and a web frontend.

> **Status: skeleton.** The frontend, a first core library and a first API are here; the API answers the dashboard's routes
> with an empty workspace until core and the store exist. `cli`, `mcp`, `executors`, `store`, `worker` and
> `evals` are packages that import and hold no logic yet; each README says what it will hold.

## Install

`mfactory` is on PyPI. It needs Python 3.15. Pass `--python 3.15` to `uv`, which downloads that version if you have none;
without it, `uv` uses the Python it finds first and refuses when that is older.

```bash
uv tool install --python 3.15 "mfactory[server]"     # or, with Python 3.15 installed: pipx install "mfactory[server]"
mfactory home init ~/my-home           # a home repository, with a docker-compose.yml
cd ~/my-home && mfactory start         # http://127.0.0.1:4747
```

`[server]` adds the API and the web page that `mfactory start` serves; leave it out for a command line
that only manages a home. `[aws]` adds the AWS Secrets Manager store for connections. Upgrade with
`uv tool upgrade mfactory`. Pipe files import `mfactory-sdk`, which is a package of its own so pipe
authors can install it without the platform. The same two wheels are attached to each GitHub release.

Two PyPI projects, then: `mfactory-sdk`, and `mfactory`, built from `packaging/mfactory` out of the
sources of `core`, `connections`, `cli` and `api`. Those four stay separate packages in this workspace.
Their libraries are repeated in `packaging/mfactory/pyproject.toml`; a test fails when one is missing.

### Publishing (maintainers)

The release workflow's `pypi` job uploads both with PyPI trusted publishing, so no token is stored.
Each project has its own GitHub environment, because PyPI refuses two pending publishers with the
same settings. On pypi.org (Account → Publishing → *Add a new pending publisher*), once per project,
with owner `danielsmag`, repository `modular-factory-platform`, workflow `release.yml`:

| PyPI project | Environment name |
| --- | --- |
| `mfactory-sdk` | `pypi-sdk` |
| `mfactory` | `pypi-mfactory` |

GitHub creates the environments the first time the workflow uses them.

## Layout

| Folder | What it holds, or will hold |
| --- | --- |
| `packages/core` | Settings and the dashboard's read models now; pipes, engine, contracts and rules, python steps, job state and claims later |
| `packages/cli` | The `mfactory` command line |
| `packages/mcp` | The factory as MCP tools (stdio, then HTTP) |
| `packages/executors` | Who carries out an agent step: Claude Code, a plain model call, others |
| `packages/store` | Job state: a git branch first, PostgreSQL and object storage later |
| `packages/worker` | Runs jobs from the queue in a sandbox |
| `packages/api` | FastAPI: the dashboard's routes and `/api/v1` now; live updates, webhooks, login and roles later |
| `packages/connections` | Connections: typed credentials, encrypted in PostgreSQL or in AWS Secrets Manager |
| `packages/evals` | `mfactory eval`: datasets, scorers, compare and gate |
| `web` | The frontend (see below) |
| `plugin` | The Claude Code plugin |
| `deploy` | docker-compose and production setup |
| `docs` | Architecture notes |
| `tests` | Tests for every package |

## The frontend

`web/` is the dashboard, on React, TypeScript and Vite. Part of it was copied from another GPLv3 project; `NOTICE` says which.

- `src/App.tsx`, `src/components/`: the page shell (sidebar, top bar, footer) as React components.
- `src/legacy/dashboard.ts`: the views, still the original imperative renderer (`// @ts-nocheck`).
  It is being replaced view by view with components; `App` mounts it once the shell is in the page.
- `src/lib/`: `dom.ts` (typed `el`/`svg` helpers), `markdown.ts`, `dag.ts`.
- `src/styles/dashboard.css`: the stylesheet, unchanged.

The page needs a server that answers the dashboard's GET routes (`/projects.json`, `/queue.json`,
`/planner.json`, `/projects/<p>/…`).
`packages/api` answers the first three (empty for now). To use another server with the same routes,
point the frontend at it through `API_URL`.

```bash
# Everything in one process, for a home repository (`mfactory home init` makes one): http://127.0.0.1:4747
uv sync --all-packages && (cd web && npm install && npm run build)
cd ~/my-home && uv run --project ~/path/to/modular-factory-platform mfactory start

# The same in Docker, with PostgreSQL, from the docker-compose.yml that `mfactory home init` writes.
# It installs the wheels of that release (the release workflow attaches them, page included).
cd ~/my-home && docker compose up -d

# API: http://127.0.0.1:4747 (see packages/api/README.md)
uv sync --all-packages && uv run mfactory-api

# Development: http://127.0.0.1:5173, routes forwarded to API_URL (default http://127.0.0.1:4747)
cd web && npm install
API_URL=http://127.0.0.1:4747 npm run dev

# Docker (api and web): http://127.0.0.1:8484 (WEB_PORT to change); API_URL points web elsewhere
docker compose -f deploy/docker-compose.yml up --build
```

The API only answers a `Host` of `127.0.0.1` or `localhost`, so nginx sends `Host: 127.0.0.1`. A
server bound to `127.0.0.1` on the host is reached from the container as `host.docker.internal`.

## Plans

- [`docs/components-plan.md`](docs/components-plan.md): every component, its state and the decisions it needs

## Development

How to work here:

- Work on a branch named `<type>/<topic>` (`feat/…`, `fix/…`, `chore/…`, `docs/…` …) and open a pull
  request into `master`. CI rejects other branch names.
- `make install` (`uv sync --all-packages`) sets up `.venv` for every package and the dev tools; `make check` runs what CI runs: ruff and pytest.
- The Python packages form a uv workspace (root `pyproject.toml`, one `uv.lock`). A package joins by getting a `pyproject.toml` and a line in `[tool.uv.workspace] members`; depend on a sibling with `[tool.uv.sources] name = { workspace = true }`.
- The pull request title carries a conventional prefix (`feat:`, `fix:`, `chore:` …). After it merges
  and CI passes, the release workflow bumps `VERSION`, tags `vX.Y.Z` and publishes a GitHub release.
  `.claude/skills/open-pr/SKILL.md` has the details.

## Licence

GPL-3.0-only. See `LICENSE` and `NOTICE`.
