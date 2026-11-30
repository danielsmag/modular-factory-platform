# modular-factory-platform

The multi-service form of [modular-factory](https://github.com/danielsmag/modular-factory): one core
library and the ways in to it — a CLI, MCP tools, workers, an API and a web frontend.

> **Status: skeleton.** Only the frontend is here, copied from modular-factory. Every other folder is
> empty and says what it will hold. Nothing runs yet.

## Layout

| Folder | What it will hold |
| --- | --- |
| `packages/core` | Pipes, engine, contracts and rules, python steps, job state and claims |
| `packages/cli` | The `mfactory` command line |
| `packages/mcp` | The factory as MCP tools (stdio, then HTTP) |
| `packages/executors` | Who carries out an agent step: Claude Code, a plain model call, others |
| `packages/store` | Job state: a git branch first, PostgreSQL and object storage later |
| `packages/worker` | Runs jobs from the queue in a sandbox |
| `packages/api` | FastAPI: REST, live updates, webhooks, login and roles |
| `packages/evals` | `mfactory eval`: datasets, scorers, compare and gate |
| `web` | The frontend (see below) |
| `plugin` | The Claude Code plugin |
| `deploy` | docker-compose and production setup |
| `docs` | Architecture notes |
| `tests` | Tests for every package |

## The frontend

`web/` is modular-factory's dashboard, copied unchanged from `web/` at commit `e4cd91b` (v0.53.0):
`dashboard.html`, `dashboard.js`, `dashboard.css`, `dag.js` and `markdown.js`.

It is a static page with no build step. It needs a server that answers the dashboard's GET routes
(`/projects.json`, `/queue.json`, `/planner.json`, `/projects/<p>/jobs/<job>/…` and the others listed
in modular-factory's `docs/design.md`, "Dashboard API"). In modular-factory that server is
`core/lib/modfactory/workspace/service.py`. Here, `packages/api` will serve the same routes, so the
page works unchanged.

## Plans

This repository follows the plans in modular-factory:

- `docs/hub/components-plan.md`: every component, its state and the decisions it needs
- `docs/superpowers/plans/2026-11-30-phase-a-skeletons.md`: the skeletons, task by task
- `docs/hub/implementation-plan.md` and `docs/adr/`: the Hub plan and its decision records

## Development

The same flow as modular-factory:

- Work on a branch named `<type>/<topic>` (`feat/…`, `fix/…`, `chore/…`, `docs/…` …) and open a pull
  request into `master`. CI rejects other branch names.
- `make check` runs what CI runs: ruff and pytest.
- The pull request title carries a conventional prefix (`feat:`, `fix:`, `chore:` …). After it merges
  and CI passes, the release workflow bumps `VERSION`, tags `vX.Y.Z` and publishes a GitHub release.
  `.claude/skills/open-pr/SKILL.md` has the details.

## Licence

GPL-3.0-only, the same as modular-factory. See `LICENSE` and `NOTICE`.
