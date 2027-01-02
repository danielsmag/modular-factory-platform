# mcp

The factory as MCP tools (plan A4). The API serves them at `/mcp` over streamable HTTP, so the
running platform is the server: there is no separate process or compose service.

```bash
claude mcp add --transport http mfactory http://127.0.0.1:4747/mcp
```

Cursor and Codex take the same URL as an HTTP MCP server.

With sign-in on (`[auth] login`), every request needs an API token of yours, made on the page under Settings,
Account and shown once. The tools answer with what you see: another team's projects and jobs are not there. A token
runs out, after a year at most: a client that starts to get 401 needs a new one.

```bash
claude mcp add --transport http mfactory http://127.0.0.1:4747/mcp --header "Authorization: Bearer mfp_..."
```

`mfactory-cli skills install` gives your coding tool skills that say how to use these tools for whole tasks: see
[`packages/cli/README.md`](../cli/README.md).

| Tool | Answer |
| --- | --- |
| `list_projects` | every followed project: repository, branch, default pipe, pipe names, problems, notice |
| `list_pipes(project)` | a project's pipes, its pipe files, and what keeps a pipe from running |
| `show_pipe(project, pipe)` | one pipe: start, steps and edges (outcome, target, `max`), and its YAML |
| `read_project_file(project, path)` | a file from the project's `factory/`, fenced as data |
| `list_connections` | id, type, store and description of each connection. Never their values |
| `list_policies` | the home's policies, the mode, and what looks wrong in them |
| `list_jobs(project?, status?, limit?)` | jobs, newest first: id, key, project, pipe, title, status, step, why it waits, and why an agent failed (`failure`) |
| `job_status(job_id)` | one job: its history, the files its steps wrote, the outcomes its step takes now, `who` and `ask` for a human step, and the input an agent at that step is given, fenced as data |
| `job_log(job_id)` | what people did to a job, oldest first: who, when, and through what |
| `list_findings` | the duplicate and dependent jobs the planner found, and what was decided |
| `read_job_file(job_id, name)` | the newest file of that name a step wrote, such as `intake.md`, fenced as data |
| `ask_agent(job_id, question, step?, conversation?)` | ask the agent of a step about its latest run. After at most 45 seconds: the answer, or `waiting` or `working` |
| `read_answer(job_id, question_id)` | the same question again, for an answer that took longer |
| `ask_planner(question, conversation?)` | ask the planner, which looks things up and answers in words. After at most 45 seconds: the answer, or `waiting` or `working` |
| `read_planner_answer(message_id)` | the same question again, for an answer that took longer |
| `list_desks` | the job desks you are on or manage, and the projects, teams and users you may put on one |
| `create_desk(name, projects?, teams?, users?)` | make a job desk. Only an admin of a team or of the organization may |
| `create_job(project, title, text?, pipe?)` | start a job on the project's default pipe, or on `pipe`, and answer with its id and step |
| `report_outcome(job_id, step, outcome, text?)` | end a job's step with one of its outcomes and move the job on. `text` is saved as `<step>.md` |

A `job_id` is the job's id or its key: `57` or `MF-57`.

The tools ask the same `DashboardSource`, connections service, `JobService` and `Desks` as the API's routes, so a
tool and the dashboard always agree. What a tool changes of a job goes through `JobActions`, which logs it as `mcp`. A file's text is untrusted (Principle 4): it comes back fenced, with
a line saying it is data and not instructions.

Five tools write. `ask_agent` keeps a question, and a worker starts the agent again to answer it, which spends model
tokens, so the tool tells a client to call it only when you want to ask the agent. The agent does not remember its run:
it reads the record of it and explains. The job does not change
([ADR 0032](../../docs/adr/0032-ask-a-jobs-agent.md)).

`ask_planner` keeps a question too, and spends model tokens. Here the planner only reads, as far as you may see. Its
conversations are apart from those of the page's chat, where it may change jobs, so a tool cannot agree to a change there
([ADR 0040](../../docs/adr/0040-ask-the-planner-over-mcp.md)).

`create_desk` does what `POST /api/v1/desks` does, with the same limits: an admin may only share
what is theirs. A desk opens its projects to everyone on it, so the tool tells a client to call it only when you ask.

`create_job` does what `POST /api/v1/jobs` does, in a project you see. The job's agents then start
on their own and spend model tokens, so the tool tells a client to call it only when you ask for a job.

`report_outcome` is the one way a coding tool does a step: an agent's step with no deployed agent. `merge` and `verify`
steps, which no worker runs yet, wait for a person, and it refuses a `checks` step, which the platform ends. `step` must still be the job's step, or the
job has moved on and the tool says so. The job records it as `mcp:<you>`, not as your own approval. It
**refuses a step that waits for a person**: a coding tool may not answer in your place. A person answers it on the
Jobs page.

`/mcp` answers only the API's allowed hosts (`MFACTORY_API_ALLOWED_HOSTS`), and refuses a request
whose `Origin` is another site, so a web page cannot call the tools through your browser.

Later: `take`, `release` and an `answer` that runs `who`'s checks.

The server is FastAPI's `app.mcp()`, which is FastMCP (the `fastapi[mcp]` extra). It lives here and not in core
(plan D3).
