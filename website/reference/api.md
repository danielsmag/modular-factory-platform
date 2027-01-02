# API

The FastAPI service answers the dashboard and `/api/v1`. It also serves MCP at `/mcp`.

On a running platform:

- Swagger UI: `http://127.0.0.1:4747/api/v1/docs`
- OpenAPI: `http://127.0.0.1:4747/api/v1/openapi.json`
- Health: `http://127.0.0.1:4747/api/v1/health`

**Authorize** in Swagger takes an API token, and `mfactory` as the write header.

## Auth

With sign-in on, a script sends an API token as `Authorization: Bearer <token>`, in place of the session cookie. A write needs `X-Requested-By: mfactory` as well. A token cannot make or remove tokens. After its expiry date it gets 401.

The API answers only a `Host` of `127.0.0.1` or `localhost` unless `MFACTORY_API_ALLOWED_HOSTS` (in a home's `.env`, `MFACTORY_DOMAIN`) says otherwise.

## Main routes

| Route | Answer |
| --- | --- |
| `GET /api/v1/health` | `status`, `version` |
| `GET /api/v1/connections` | connections, secrets masked |
| `POST /api/v1/connections`, `PUT`/`DELETE …/{id}`, `POST …/{id}/test` | add, edit, delete, test |
| `GET /api/v1/agents`, `GET /api/v1/agents/{name}` | defaults and drafts |
| `POST /api/v1/agents/{name}/deploy` | deploy a draft |
| `GET /api/v1/evals`, `GET /api/v1/evals/{id}` | eval runs |
| `POST /api/v1/jobs` | start a job |
| `GET /api/v1/jobs`, `GET /api/v1/jobs/{id}` | list, and one job |
| `GET /api/v1/alerts` | the open jobs that need something of you |
| `GET /api/v1/jobs/{id}/runs/{run}/events` | a run's trace |
| `GET /api/v1/jobs/{id}/runs/{run}/stream` | the same as server-sent events |
| `POST /api/v1/jobs/{id}/outcome` | answer a step |
| `PUT /api/v1/jobs/{id}/assignee` | assign the job |
| `PUT /api/v1/jobs/{id}/priority` | say how urgent the job is |
| `PUT /api/v1/jobs/{id}/effort` | say how hard the job's agents think |
| `POST /api/v1/jobs/{id}/stop` | end a job as rejected, with a reason or the job it duplicates |
| `PUT /api/v1/jobs/{id}/waiting`, `POST …/continue` | wait, and end the wait |
| `POST /api/v1/planner/messages` | ask the planner; a worker answers |
| `GET /api/v1/planner`, `GET …/conversations/{id}` | your conversations, and one with its answers |
| `GET /planner.json` | what the planner found in the jobs you see, and your scheduled questions |
| `PATCH`, `DELETE /api/v1/planner/tasks/{id}`, `POST …/read` | pause or continue a scheduled question, delete it, and mark its answer as read |
| `POST /api/v1/planner/findings/{id}/decision` | hold the job, stop it, or turn the finding down |
| `GET /api/v1/policies` | the home's policies |
| `GET /api/v1/budgets`, `PUT …/organization`, `PUT …/projects/{project}` | what was spent this month, and the monthly cap |
| `GET /api/v1/audit` | who changed users, teams, desks, tokens and connections |
| `POST /mcp` | MCP tools |

The dashboard also reads `/projects.json` and `/queue.json`.

People, teams, desks and account routes live under `/api/v1/users`, `/api/v1/teams`, `/api/v1/desks` and `/api/v1/account`. The OpenAPI page is the full list.

## Next

- [MCP tools](/reference/mcp)
- [Environment variables](/reference/environment)
