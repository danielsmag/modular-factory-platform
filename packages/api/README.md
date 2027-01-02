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
| `GET /planner.json` | what the planner found in the jobs you see ([ADR 0038](../../docs/adr/0038-the-planner-compares-open-jobs.md)): `findings` (the open ones first, each with its two jobs and the `decisions` you may take), `open` (how many), `scanned_at`, `error` of the last scan, and `off`, why it does not look. Also your scheduled questions: `tasks`, each with `when`, `next_due`, the `last` answer and whether it is `unread`, and `tasks_off`, why none is asked |
| `GET /api/v1/health` | `status`, `version` |
| `GET /api/v1/connections` | `configured`, `error`, `connections` (secrets masked), `stores`, `default`, `types` |
| `POST /api/v1/connections`, `PUT`/`DELETE /api/v1/connections/{id}`, `POST …/{id}/test` | add, edit, delete, test. Writes need `X-Requested-By: mfactory`, as the agents' and evals' do |
| `GET /api/v1/agents` | every default and draft: `kind`, settings, `status` (`live`, `changed`, `not-deployed`), `deployed`, `last_eval`; the loader's `problems`; `store_error` |
| `GET /api/v1/agents/{name}` | one agent: the above, the prompt in its default and extra parts, `files` with their text, eval `cases`, `deployments` and `runs` |
| `GET /api/v1/agents/{name}/card` | a remote agent's card (`name`, `version`, `skills`, `url`) and when it was read, at most every 5 minutes; `error` when it cannot be |
| `GET /api/v1/policies` | the home's `policies/`, the mode, and `problems` |
| `GET /api/v1/policies/agents/{name}` | each tool of the agent as allowed or refused, and by which policy |
| `GET /api/v1/budgets` | what each project you see spent this month, and the organization for its admin: `spent_usd`, `expected_usd`, `monthly_usd` (null: no cap), `warning` (`reached`, `expected` or null), `runs_out_at`, `unpriced` ([ADR 0045](../../docs/adr/0045-monthly-budgets.md)) |
| `GET /api/v1/budgets/warnings` | only the budgets with a `warning`. Empty for who is no admin |
| `PUT /api/v1/budgets/organization`, `PUT /api/v1/budgets/projects/{project}` | body `{"monthly_usd"}`, null for no cap. 204; 400 for an amount that is none, 403 for who is no admin, 404 for an unknown project |
| `GET /api/v1/audit` | who changed users, teams, desks, tokens and connections, newest first, 500 at a time: `entries` and `older`. `?before=<id>` gives those before a row. 403 for who is no admin, 503 without a database ([ADR 0047](../../docs/adr/0047-audit-log.md)) |
| `POST /api/v1/agents/{name}/deploy` | body `{"eval_run": 12}` or `{}`. 201 with a new version, 200 when the draft already matches the latest one, 409 with `problems` for a broken draft, a default, or a stale eval run |
| `GET /api/v1/evals`, `GET /api/v1/evals/{id}` | eval runs (`?agent=`), and one run with its cases |
| `POST /api/v1/evals` | the CLI posts a finished run. The pass count is worked out again from its cases |
| `POST /api/v1/jobs` | body `{"project", "pipe"?, "title", "text", "priority"?, "effort"?}`: a job on the project's pipe (its default when not named), as it is now. 404 for an unknown project or a pipe that cannot run |
| `GET /api/v1/jobs`, `GET /api/v1/jobs/{id}` | jobs, newest first (`?project=&status=`), and one job: its `history`, its `runs` (each try of a step by a worker: `status`, `started_at`, `ended_at`, `usage`), its `files`, and what its step takes now (`outcomes`, `who`, `ask`, `shows`) |
| `GET /api/v1/alerts` | the open jobs that need something of you, the most urgent first and of those the newest, as in the list, each with `need`: `wait` (it waits for you or a team of yours), `answer` (its step takes your answer) or `stuck` (it goes on only when somebody sees to the cause). A job assigned to someone else is not among them |
| `GET /api/v1/jobs/{id}/runs/{run}/events` | what the agent did in one run: `?after=<rev>` gives only what changed since, and `cursor` is what to ask with next. Each event is a `text` (a turn of the model's answer), a `tool` call with its answer, a `note` or an `error`; one that is still live is updated in place, so it keeps its `seq` and gets a new `rev` |
| `GET /api/v1/jobs/{id}/runs/{run}/stream` | the same as server-sent events that go on while the run does (`event`, `run`, `end`; the browser's `Last-Event-ID` resumes). 503 when the API cannot listen to the database: ask for the events instead |
| `GET /api/v1/jobs/{id}/files/{name}` | the newest file of that name, such as `intake.md`, as text |
| `POST /api/v1/jobs/{id}/outcome` | body `{"step", "outcome", "text"?, "by"?}`: answers a human step, or reports any step's outcome by hand. 409 when the job has moved on from `step`, or the step takes no such outcome. `text` is saved as `<step>.md` |
| `POST /api/v1/jobs/{id}/stop` | body `{"reason"}` or `{"duplicate_of", "reason"?}`: ends the job as `rejected`, whatever its step ([ADR 0035](../../docs/adr/0035-people-stop-jobs.md)). 409 when it has finished, or without a reason |
| `PUT /api/v1/jobs/{id}/assignee` | body `{"username"}` or `{"team"}`: assigns the job, or to nobody with neither. Needs sign-in |
| `PUT /api/v1/jobs/{id}/priority` | body `{"priority"}`: `urgent`, `high`, `normal` or `low` ([ADR 0043](../../docs/adr/0043-job-priority.md)). Workers take the most urgent job first. 409 when the job has finished |
| `PUT /api/v1/jobs/{id}/effort` | body `{"effort"}`: `default`, `low`, `medium` or `high` ([ADR 0046](../../docs/adr/0046-job-effort.md)). The job's next agent run uses it. 409 when the job has finished |
| `PUT /api/v1/jobs/{id}/waiting`, `POST /api/v1/jobs/{id}/continue` | makes the job wait for a user or a team (`{"username" or "team", "reason"}`) or for another job (`{"job", "reason"?}`, ended by that job reaching `done`; no sign-in needed), and ends the wait (`{"text"?}`, saved as `waiting.md`). While it waits, no worker claims it and `outcome` answers 409. Waiting for a user or a team needs sign-in |
| `GET /api/v1/planner` | your conversations with the planner, and `error` when it cannot be asked ([ADR 0036](../../docs/adr/0036-the-planner.md)) |
| `GET /api/v1/planner/conversations/{id}` | its `messages`: `status`, `answer`, `error`, and `calls`, what the planner looked at and, with `change`, what it changed. 404 for another user's |
| `POST /api/v1/planner/messages` | body `{"question", "conversation"?, "context"?, "tz"?}`. 202: a worker answers it, so read the conversation. 409 while its last message has no answer |
| `POST /api/v1/planner/findings/{id}/decision` | body `{"decision"}`: `hold` the job until the other is done, `stop` it as a duplicate, or `dismiss` the finding. Done as you, and logged. 204; 403 when you may not stop it, 404 for a finding you do not see, 409 once it is decided |
| `PATCH /api/v1/planner/tasks/{id}`, `DELETE`, `POST …/read` | your scheduled questions ([ADR 0039](../../docs/adr/0039-scheduled-questions-to-the-planner.md)), which are made and changed in the chat. Body `{"enabled"}` pauses one or lets it go on; the others delete it, and mark its answers as read. 204; 404 for another user's |
| `GET /api/v1/docs` | the Swagger UI page. **Authorize** takes an API token, and `mfactory` as the write header |
| `GET /api/v1/openapi.json` | the OpenAPI schema |
| `POST /mcp` | the MCP tools over streamable HTTP; see `packages/mcp/README.md` |

With sign-in on, a script sends an API token, made on the Account page, as `Authorization: Bearer <token>`, in place of
the session cookie. A write needs `X-Requested-By: mfactory` as well. A token cannot make or remove tokens. It works
for 1 to 365 days, as chosen when it is made (`expires_in_days`, 90 by default), and then gets 401
([ADR 0048](../../docs/adr/0048-api-tokens-expire.md)). One from before tokens had an end goes on working.

Like the dashboard's own server, it answers only a `Host` of `127.0.0.1` or `localhost`, unless
`MFACTORY_API_ALLOWED_HOSTS` names others. Over https the session cookie is `Secure` ([ADR 0044](../../docs/adr/0044-https-for-other-machines.md)).

```bash
uv sync --all-packages        # from the repository root
uv run mfactory-api                      # http://127.0.0.1:4747
```

| Variable | Default |
| --- | --- |
| `MFACTORY_API_HOST` | `127.0.0.1` |
| `MFACTORY_API_PORT` | `4747` |
| `MFACTORY_API_ALLOWED_HOSTS` | `127.0.0.1,localhost` (comma-separated) |
| `FORWARDED_ALLOW_IPS` | `127.0.0.1,::1` (uvicorn's). The proxies whose `X-Forwarded-Proto` is believed |
| `MFACTORY_DATABASE_URL` | unset. The platform database (PostgreSQL): deployments and eval runs are kept there. Without it, the agent routes still list agents and answer 503 to a deploy |
| `MFACTORY_HOME` | unset. A home repository: the dashboard shows every project it follows, read from GitHub (wins over `MFACTORY_API_REPO`) |
| `MFACTORY_API_REPO` | unset: an empty workspace. A repository path: the dashboard shows that project, its settings and its pipes |

With the frontend: `cd web && npm run dev` forwards the dashboard's routes to port 4747 by default.

```bash
MFACTORY_API_REPO=~/path/to/project uv run mfactory-api   # one project's pipes and settings on the dashboard
```
