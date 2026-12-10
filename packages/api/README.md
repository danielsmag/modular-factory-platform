# api

The FastAPI service. It answers the dashboard's GET routes (`/projects.json`, `/queue.json`,
`/planner.json`) and the versioned API under `/api/v1`. Later: live updates (SSE), GitHub and Jira
webhooks, login (OIDC) and roles. It also serves the MCP tools at `/mcp` (`packages/mcp`).

Status: skeleton. It depends on `packages/core` for settings and what the dashboard reads. The routes work and return the right shapes, with no projects, because core and
the store are still empty. `DashboardSource` (in `mfactory_core`) is where they plug in, and `container.py` (a `dependency-injector` container, the composition root) is the only place that picks the implementation.

| Route | Answer |
| --- | --- |
| `GET /projects.json` | `projects`, `plan_usage` |
| `GET /queue.json` | `rows`, `errors` |
| `GET /planner.json` | `findings`, `counts`, `alert_at`, `scanned_at`, `next_due`, `errors` |
| `GET /api/v1/health` | `status`, `version` |
| `GET /api/v1/connections` | `configured`, `error`, `connections` (secrets masked), `stores`, `default`, `types` |
| `POST /api/v1/connections`, `PUT`/`DELETE /api/v1/connections/{id}`, `POST …/{id}/test` | add, edit, delete, test. Need `X-Requested-By: mfactory` |
| `GET /api/v1/docs` | the interactive OpenAPI page |
| `POST /mcp` | the MCP tools over streamable HTTP; see `packages/mcp/README.md` |

Like the dashboard's own server, it answers only a `Host` of `127.0.0.1` or `localhost`.

```bash
uv sync --all-packages        # from the repository root
uv run mfactory-api                      # http://127.0.0.1:4747
```

| Variable | Default |
| --- | --- |
| `MFACTORY_API_HOST` | `127.0.0.1` |
| `MFACTORY_API_PORT` | `4747` |
| `MFACTORY_API_ALLOWED_HOSTS` | `127.0.0.1,localhost` (comma-separated) |
| `MFACTORY_HOME` | unset. A home repository: the dashboard shows every project it follows, read from GitHub (wins over `MFACTORY_API_REPO`) |
| `MFACTORY_API_REPO` | unset: an empty workspace. A repository path: the dashboard shows that project, its settings and its pipes (no jobs yet) |

With the frontend: `cd web && npm run dev` forwards the dashboard's routes to port 4747 by default.

```bash
MFACTORY_API_REPO=~/path/to/project uv run mfactory-api   # one project's pipes and settings on the dashboard
```
