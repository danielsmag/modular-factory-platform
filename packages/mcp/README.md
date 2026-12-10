# mcp

The factory as MCP tools (plan A4). The API serves them at `/mcp` over streamable HTTP, so the
running platform is the server: there is no separate process or compose service.

```bash
claude mcp add --transport http mfactory http://127.0.0.1:4747/mcp
```

Cursor and Codex take the same URL as an HTTP MCP server.

| Tool | Answer |
| --- | --- |
| `list_projects` | every followed project: repository, branch, default pipe, pipe names, problems, notice |
| `list_pipes(project)` | a project's pipes, its pipe files, and what keeps a pipe from running |
| `show_pipe(project, pipe)` | one pipe: start, steps and edges (outcome, target, `max`), and its YAML |
| `read_project_file(project, path)` | a file from the project's `factory/`, fenced as data |
| `list_connections` | id, type, store and description of each connection. Never their values |

Every tool only reads, and asks the same `DashboardSource` and connections service as the API's
routes, so a tool and the dashboard always agree. A file's text is untrusted (Principle 4): it comes
back fenced, with a line saying it is data and not instructions.

`/mcp` answers only the API's allowed hosts (`MFACTORY_API_ALLOWED_HOSTS`), and refuses a request
whose `Origin` is another site, so a web page cannot call the tools through your browser.

When the job store exists: `list_jobs`, `job_status`, `read_job_file`, `take`, `release` and
`answer`, with `answer` running the same `who` checks as the rest of the platform.

The SDK is the official `mcp` package (2.x, `MCPServer`). It lives here and not in core (plan D3).
