# MCP and skills

The API serves MCP tools at `/mcp` over streamable HTTP. The running platform is the server. There is no separate process.

## Add the server

With sign-in on, every request needs an API token, made on the page under your name, API tokens, and shown once. It [expires](/guides/people-teams-desks#api-tokens) after a year at most: if the tools start to answer 401, make a new one.

```bash
claude mcp add --transport http mfactory http://127.0.0.1:4747/mcp --header "Authorization: Bearer mfp_..."
```

Cursor and Codex take the same URL as an HTTP MCP server.

The tools answer with what you see. Another team's projects and jobs are not there.

## Skills

`mfactory-cli skills install` teaches Claude Code, Codex and Cursor how to work with the platform:

```bash
mfactory-cli skills install
mfactory-cli skills install --tool claude --user
mfactory-cli skills install --tool cursor --tool codex --home
mfactory-cli skills update
```

| Skill | For |
| --- | --- |
| `mfactory-ask` | questions about projects, pipes, jobs, runs and policies. It only reads |
| `mfactory-jobs` | starting, following, unblocking and finishing jobs |
| `mfactory-debug-job` | finding why a job or a step failed |
| `mfactory-write-agent` | writing, evaluating and deploying an agent, in the home |
| `mfactory-write-pipe` | writing a pipe, in a project's repository |
| `mfactory-setup-home` | installing the platform, and a home's projects, connections, settings and policies |

A new home has them already: `mfactory-init` writes them when it makes one.

`--user` puts them in your own folder. `--home` puts them in the home repository: commit them, and the team has them there. Commit `.mfactory-skills.json` too.

`install` prints how to add the MCP server. No token is written anywhere.

## Write tools

Five tools write: `ask_agent`, `ask_planner`, `create_desk`, `create_job`, `report_outcome`. Each spends tokens or changes the platform, so a client should call them only when you ask.

`report_outcome` refuses a step that waits for a person. A person answers it on the Jobs page. The job records a tool's outcome as `mcp:<you>`, not as your own approval.

`/mcp` answers only the API's allowed hosts, and refuses a request whose `Origin` is another site.

## Next

- [MCP tools](/reference/mcp)
- [CLI](/reference/cli)
