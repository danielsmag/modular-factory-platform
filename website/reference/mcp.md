# MCP tools

The API serves these tools at `/mcp`. A `job_id` is the job's id or its key: `57` or `MF-57`.

With sign-in on, every request needs `Authorization: Bearer mfp_...`.

## Read

| Tool | Answer |
| --- | --- |
| `list_projects` | every followed project: repository, branch, default pipe, pipe names, problems, notice |
| `list_pipes(project)` | a project's pipes, its pipe files, and what keeps a pipe from running |
| `show_pipe(project, pipe)` | one pipe: start, steps and edges, and its YAML |
| `read_project_file(project, path)` | a file from the project's `factory/`, fenced as data |
| `list_connections` | id, type, store and description of each connection. Never their values |
| `list_policies` | the home's policies, the mode, and what looks wrong in them |
| `list_jobs(project?, status?, limit?)` | jobs, newest first |
| `job_status(job_id)` | one job: history, files, outcomes the step takes now |
| `read_job_file(job_id, name)` | the newest file of that name a step wrote, fenced as data |
| `job_log(job_id)` | what people did to a job: who, when, and through what |
| `list_findings` | the duplicate and dependent jobs the planner found |
| `ask_planner(question, conversation?)` | ask the planner; here it only reads |
| `read_planner_answer(message_id)` | the same question again, for an answer that took longer |
| `ask_agent(job_id, question, step?, conversation?)` | ask the agent of a step about its latest run |
| `read_answer(job_id, question_id)` | the same question again, for an answer that took longer |
| `list_desks` | the job desks you are on or manage |

A file's text is untrusted. It comes back fenced, with a line saying it is data and not instructions.

## Write

| Tool | What it does |
| --- | --- |
| `create_desk(name, projects?, teams?, users?)` | make a job desk. Only an admin of a team or of the organization may |
| `create_job(project, title, text?, pipe?)` | start a job and answer with its id and step |
| `report_outcome(job_id, step, outcome, text?)` | end a job's step with one of its outcomes |

::: warning Call write tools only when asked
`create_job` starts agents that spend model tokens. `ask_agent` starts the agent again to answer. `ask_planner` runs the planner, which changes nothing here: a change or a scheduled question is for the chat on the page. `create_desk` opens its projects to everyone on it. `report_outcome` refuses a step that waits for a person.
:::

`report_outcome` is the way a coding tool does a step that no worker runs yet, such as `checks`, `merge` and `verify`. `step` must still be the job's step.

See [MCP and skills](/guides/mcp-and-skills).
