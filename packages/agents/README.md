# agents

The platform's agents, and the evals that check them. Pipes name agents in their steps; this package
is where an agent is defined, extended and tested.

| State | Where it lives | Who uses it |
| --- | --- | --- |
| Default | `src/mfactory_agents/builtin/<name>/`, shipped with the app | always, and it changes only with a release |
| Draft | `<home>/agents/<name>/`, files in the home repository | the developer and `mfactory-cli eval` |
| Deployed | a numbered snapshot in PostgreSQL | the running system |

Default agents are never copied into the home. The developer adds their own agents, or extends a
default with more prompt text and more tools.

```
<home>/agents/
  reviewer/                 # extends the app's default "reviewer"
    agent.yaml
    extra.md
    tools.py
    evals/cases.yaml
  ticket-triage/            # a custom agent
    agent.yaml
    prompt.md
    evals/cases.yaml
```

Extending a default:

```yaml
schema: 1
extends: reviewer             # a default agent, managed by the app
extra_prompt: extra.md        # appended after the default's prompt
extra_tools: [lookup_ticket]  # added to the default's tools; a function in tools.py
model: anthropic:claude-sonnet-5-5   # optional: any plain key replaces the default's value
```

A custom agent:

```yaml
schema: 1
description: Sorts a new ticket.
model: anthropic:claude-opus-5-5
prompt: prompt.md
tools: [lookup_ticket]
outcomes: [ACCEPT, NEEDS-INFO, REJECT]
```

A tool is a typed Python function with a docstring in the agent's `tools.py`. Both the type hints and
the docstring are what the model sees:

```python
def lookup_ticket(ticket_id: str) -> str:
    """The title and body of a ticket."""
    ...
```

Eval cases, in `evals/cases.yaml`:

```yaml
pass_rate: 0.9                # default 1.0
cases:
  - name: rejects-missing-tests
    input: |
      Review this diff: ...
    expect:
      outcome: CHANGES                  # the OUTCOME: word the answer ends with
      contains: [tests]                 # words in the answer, in any letter case
      tools: [lookup_ticket]            # these tools were called, in any order
      judge: Names the missing tests as the reason.   # an LLM judge; only where the others cannot say
```

The editor can check both files against `schema/agent.schema.json` and `schema/cases.schema.json`.

## Using other systems

An agent can use the tools of GitHub, of Jira and Confluence, and of any system that has an MCP server. GitHub and
Jira need only the connections the platform already uses. For another system, make an `mcp` connection in Settings →
Connections (its Test button lists the tools). Then name it in `agent.yaml`:

```yaml
extends: intake
extra_prompt: extra.md          # when to look something up
connections:
  docs: read                    # every tool the server marks as read-only
  tracker: [get_ticket]         # or only the tools named, which may write
```

To have `intake` find duplicates and read what a request links to, and `spec` read the pages behind it:

```yaml
# agents/intake/agent.yaml
extends: intake
extra_prompt: extra.md          # "Look for an issue that asks for the same thing. When you find one, ask about it."
connections:
  github: read                  # the job's project's GitHub connection
  jira_default: read
```

```yaml
# agents/spec/agent.yaml
extends: spec
extra_prompt: extra.md          # "Read the tickets and Confluence pages the request names."
connections:
  github: read
  jira_default: read
```

| Name in `agent.yaml` | What the agent reaches |
| --- | --- |
| `github` | The GitHub connection the job's project names, else `github_default` |
| a `github_app` connection | The job's repository only, and only to read, so no tool that writes can be named |
| a `github` connection | All its token can reach |
| a `jira` connection | Jira, and Confluence when the token has its scopes. An Atlassian admin must allow API tokens |
| an `mcp` connection | Its server's tools |

GitHub's tools are those of its repositories, issues and pull requests; a tool of another area can be named. GitHub
Enterprise is not supported. See [ADR 0026](../../docs/adr/0026-agents-use-github-and-jira.md).

The model sees each tool as `<connection id>__<tool>`, and an eval case may expect it by that name. With `extends` the
connections are added to the default's. A connection that is missing or refused makes the step wait with the reason; a
tool that fails during a run answers with it. An answer is cut as a workspace tool's is. `mfactory-cli eval` reads the
connection from `MFACTORY_CONN_<ID>`, as `Connection.get` does:
`MFACTORY_CONN_DOCS='{"conn_type": "mcp", "url": "https://mcp.example.com/mcp", "token": "..."}'`. The scheduler's
`read-reply` agent gets no connections, and `mfactory-cli` cannot use a `github_app` one.

**Anyone who can open an issue can try to steer the agent**, so give a connection's token as little access as you can.
On a repository that is not private, a job whose agent used a connection keeps what its agents write off GitHub
([ADR 0025](../../docs/adr/0025-agents-use-other-systems.md)). That does not cover code a `build` agent commits.

## An agent that runs elsewhere

A step can be done by an agent the platform does not run, such as the security team's own, when it speaks
[A2A](https://a2a-protocol.org). Make an `a2a` connection in Settings → Connections: the agent's URL and its token. Its
Test button reads the agent's card. Then name it in a folder of its own, and deploy that:

```yaml
# agents/security-review/agent.yaml
description: The security team's review of a change. Their agent, on their model.
a2a: ciso_agent                 # the connection
outcomes: [PASS, FAIL]          # required: the agent is asked to end its answer with one
timeout_minutes: 60             # the longest the platform waits for one answer. Default 60
```

No other key goes with `a2a`: they say how the platform runs an agent. It has no eval cases and may not have a default
agent's name.

```yaml
# a pipe of the project
security-review:
  type: agent
  reads: [request, spec.md, diff.md]     # required: this is what is sent out
  on: { PASS: approve, FAIL: { to: build, max: 2 } }
```

The agent is sent what `reads` names, and which job, project, repository, branch and pull request it is for. It gets no
workspace. Policies see the sending as a tool that writes, `a2a__ciso_agent`. On a repository that is not private the
job keeps what its agents write off GitHub. See [ADR 0030](../../docs/adr/0030-remote-agents.md).

An agent on Amazon Bedrock AgentCore Runtime is named the same way, with an `agentcore` connection in place of the `a2a`
one ([packages/connections](../connections/README.md#tools-for-agents)). Such an agent must:

- return its task at once and work in the background: a call is cut after 60 seconds;
- answer `/ping` with `HealthyBusy` while it works, or AgentCore may stop it as idle;
- fetch the repository's code itself, with its own credentials.

## Working on the project's files

An agent answers from the text it is given, unless its `agent.yaml` says it may look at the project:

```yaml
workspace: write           # none (the default), read or write
key: my-gateway            # the connection the model's API key comes from (see below)
timeout_minutes: 30        # a cap on one run
max_tokens_total: 2000000  # a cap on the tokens one run may use, read and written
```

With `workspace: read` or `write`, the worker opens a copy of the job's repository in the sandbox and gives the run these
tools (`workspace_tools.py`): `list_files`, `read_file` (by line range), `search`, `run` (a shell command in the
repository's root, such as its tests) and `diff`; with `write` also `write_file`, `edit_file` (replace one exact match)
and `delete_file`. Each answer is cut to a size a model can read, and a failure in the workspace is an answer, not an
error, so the model can try something else. The agent never commits: the worker commits what a `write` agent changed
and opens a pull request ([packages/worker](../worker/README.md)). A run that passes `timeout_minutes` or
`max_tokens_total` fails, and a failed run is retried, then escalated, as for any agent.

The default **`build`** agent is the one that makes a change: `workspace: write`, outcomes `READY` and `BLOCKED`, 150
steps, 30 minutes, 2 million tokens. To change it, make `agents/build/` in the home with `extends: build`: an `extra_prompt`
with the project's way of working, another `model`, or other caps.

### A project's own skills, rules and hooks

An agent with a workspace follows what the job's repository already keeps for Claude Code, Cursor and tools like them:

| In the repository | What the agent gets |
| --- | --- |
| `<name>/SKILL.md` under `.claude/skills/`, `.cursor/skills/` or `.agents/skills/`, at the root or in a folder (then it is for that folder) | Each skill's name, description and path in its input; it reads the file when its task matches. One with `disable-model-invocation: true` is left out, and one kept in several of these is listed once |
| `AGENTS.md`, `CLAUDE.md`, `.claude/CLAUDE.md`, `GEMINI.md`, `.cursorrules`, `.windsurfrules`, `.github/copilot-instructions.md` | The text in its input, once when several are the same. `AGENTS.md`, `CLAUDE.md` or `GEMINI.md` in a folder is named, to read before working there. What a tool remembers outside the repository, or in a file git ignores (`CLAUDE.local.md`), is not there to read |
| `.claude/rules/**/*.md` | The rule's text in its input (40,000 characters in all with the files above; the rest are named). A rule with `paths` is named with them, to read before working on those files |
| `.cursor/rules/**/*.mdc` | The same: `alwaysApply: true` is given whole, one with `globs` or a `description` is named with it, and one with none of these is left out |
| `hooks` in `.claude/settings.json` | `SessionStart`, `PreToolUse` and `PostToolUse` commands, run in the sandbox around the workspace tools |
| `.cursor/hooks.json` | The same for `sessionStart`, `preToolUse`, `postToolUse`, `beforeShellExecution`, `afterShellExecution`, `beforeReadFile` and `afterFileEdit` |

A hook sees the names and fields of the tool it was written for. For Claude Code `run` and `delete_file` are `Bash`, `write_file` is `Write`, `edit_file` is
`Edit`, `read_file` is `Read`, `search` is `Grep` and `list_files` is `LS`; for Cursor `run` is `Shell`, `write_file` and
`edit_file` are `Write`, and `delete_file` is `Delete`. Exit code 2, or a `deny` or `ask` decision,
refuses the call and gives the model the reason; any other failure lets it go on, unless a Cursor hook has `failClosed`. What a hook changes in the files, such
as a formatter, is part of the commit. Other events (`Stop` among them), hooks that are not a `command`, ones with `if` or
`args`, and `updatedInput` are not supported, nor is `env` from `sessionStart`. A hook's program must be in the sandbox image.

**Plugins** kept in the repository add their skills (named `<plugin>:<skill>`), hooks and Cursor rules. All of them are used:
each folder with a `.claude-plugin/plugin.json` or `.cursor-plugin/plugin.json`, and each folder a `marketplace.json` in the
repository lists. `"<name>@<marketplace>": false` in `enabledPlugins` of `.claude/settings.json` turns one off. One that must
be downloaded is not used, and neither are a plugin's commands, agents and MCP servers; the trace says so.

Everything here is on unless a step of the pipe narrows it. Its `skills: [name]` offers only those skills (`[]`
none), `plugins: [tools/lint]` uses only the plugins in those folders (`[]` none), and `hooks: false` runs no hook.

The model's **key** is looked up when a run starts, not written in the file: the connection named by `key:`, else the
connection `<provider>_default` (`anthropic_default`, `openai_default`), else the provider's environment variable
(`ANTHROPIC_API_KEY`, `OPENAI_API_KEY`). A connection is an `anthropic` one, or an `llm` one with a `provider` (`openai`),
a key, and a base URL for a gateway or a local model. `mfactory-cli` has no connections, so it reads the environment only.

## Policies

The home's `policies/` folder says which tools an agent may call ([ADR 0027](../../docs/adr/0027-policies.md)). One file
is one policy, named after the file:

```yaml
# policies/legal.yaml
schema: 1
description: The legal team's jobs change no file and write to no other system.
teams: [legal]                   # also: agents, except, pipes, projects
forbid:
  - tools: [write_file, edit_file, delete_file]
  - tools: ["*__*"]              # every tool of every connection ...
    writing: true                # ... that its server does not mark as read-only
```

- A call goes through when a policy that applies to the run permits it and none forbids it. `base.yaml`, which the
  home starts with, permits everything.
- A policy that names two attachments applies when both match; one that names none is for every run. A job's teams are
  the team it is assigned to and the team that owns its project.
- A tool is named as the model sees it: a workspace tool (`read_file`, `run`), a function of `tools.py`, or
  `<connection id>__<tool>`. `writing: true` keeps the ones that can change something; every `tools.py` function counts.
- The `planner`'s tools are the platform's own, such as `stop_job`; its page lists them. To let it only read, forbid
  `"*"` with `writing: true` for `agents: [planner]`.
- A refused call is answered with the policy's name and description, and the run goes on. The trace shows it as failed.
- `mode: log` in a file, or `[policies] mode = "log"` in `platform.toml` for all, refuses nothing and notes in the
  run's trace what it would have. The default is `enforce`, in a new home too: to try a policy first, put `mode: log` in
  its file ([ADR 0041](../../docs/adr/0041-policies-enforce-in-a-new-home.md)).
- The folder is read when a run starts. A file that cannot be read parks the step.
- A pipe's name is chosen in the project's repository, so attach what must hold by `teams`, `projects` or `agents`.
- The **Policies** page (under Agents) lists them and what looks wrong in them, such as a misspelled tool; an agent's
  page shows each of its tools as allowed or refused. A file that cannot be read is also on the dashboard's banner.
  The API is `GET /api/v1/policies` and `GET /api/v1/policies/agents/{name}`, and the MCP tool `list_policies`.

## Deploy

Editing a file changes only the draft. The system keeps using the last deployed snapshot until the
developer deploys again, so a half-edited prompt never reaches a running job. A draft whose
`content_hash` differs from its latest snapshot's is "changed since deploy".

```bash
mfactory-cli agents deploy reviewer                 # run the evals, then deploy if they pass
mfactory-cli agents deploy reviewer --skip-evals
```

or the API route the CLI calls, `POST /api/v1/agents/{name}/deploy` with `{"eval_run": 12}` or `{}`.
Deploy uploads no files: the API has the home mounted, so it loads the draft itself and stores a
snapshot: the merged settings and prompt, and every file of the folder. It refuses a draft with
problems, a default (always live), and an eval run that tested a different draft than the one in the
home now. Deploying a draft that already matches its latest snapshot stores nothing.

"Deployed" means a job runs it: `mfactory-worker` runs a job step's agent from its latest snapshot (a draft in the
home is never used), rebuilt by `agent_from_deployment`, which writes the snapshot's files to a folder so `tools.py` can
be imported as deployed. A step runs the agent named after it; a `review` step runs `reviewer`.

The tables come from Alembic revision `0002` in `packages/core`, applied by `mfactory-init`:

| Table | Holds |
| --- | --- |
| `mfactory_agent_deployments` | `name`, `version` (per name, from 1), `content_hash`, `spec` and `files` (JSON), `eval_run_id`, `deployed_at` |
| `mfactory_eval_runs` | one run of an agent's cases: counts, `pass_rate` and the `required_rate` it was held to, `cases` (JSON: checks, answer, tool calls, judge reason), `source` (`cli`), `started_at`, `seconds` |

## Rules

- The folder name is the agent's name: lowercase letters, digits and hyphens. A folder whose name starts
  with `_` or `.` is skipped, so `_example` can sit there.
- `extends` names a default only, so one level. A draft with a default's name must have `extends`;
  otherwise the loader says to add it or rename the folder.
- With `extends`: `extra_prompt` is added after the default's prompt, `extra_tools` are added to its
  tools, `prompt` and `tools` replace them, and any other key replaces the default's value. Without
  `extends`: `prompt` and `model` are required, and `extra_*` keys are a mistake.
- An extended agent runs the default's eval cases and its own. An own case with the name of one of the
  default's replaces it. `pass_rate` is the folder's, else the default's.
- When the spec declares `outcomes`, the agent ends its answer with `OUTCOME: <NAME>`; the runner adds
  that instruction to the prompt.
- Model keys come from a connection or the environment, never from `agent.yaml`. `key` names a connection, not a key.
- A broken agent is reported and the others still load. A broken draft keeps its name: it does not
  fall back to the default it would have replaced.
- **The API never imports `tools.py`.** Reading an agent lists the tools with `ast`; only the CLI's
  runner imports the file and runs the developer's code.

## Code

Reading and deploying agents needs only PyYAML and psycopg, so the API can show and deploy them without
LangGraph. Running them is the `run` extra, `mfactory-agents[run]`, which `mfactory-cli` installs.

| File | Holds |
| --- | --- |
| `model.py` | `AgentSpec`, `AgentSet`, `EvalCase`, `AgentError`; frozen dataclasses. `content_hash` says what an agent does |
| `loader.py` | `AgentLoader`: the defaults from package resources, the drafts from the home, `extends` merged |
| `tools.py` | tool names and problems with `ast` (safe); importing the functions (runner only) |
| `runner.py` | the `AgentRunner` protocol (a run takes tools of its own), `AgentResult` with its `usage`, `OUTCOME:` parsing |
| `langgraph_runner.py` | `LangGraphRunner`: the only module that imports LangGraph. Checks the caps between steps, and sends a job's effort to a model known to take it (`TAKE_EFFORT` and LangChain's profiles) |
| `project_guides.py` | a repository's own skills and rules, as text for an agent's input |
| `project_plugins.py` | the plugins a repository holds |
| `project_hooks.py` | a repository's own hooks, run around the workspace tools |
| `workspace_tools.py` | the tools of an agent with a `workspace`, over a `WorkspaceAccess` the worker provides |
| `mcp_tools.py` | the tools of an agent's `connections`, from their MCP servers (the `run` extra) |
| `evals.py` | `EvalRunner`, `EvalReport`, and the `Judge` and `TrajectoryChecker` protocols |
| `records.py` | an eval report as JSON: what the CLI posts and the platform stores |
| `store.py` | `AgentStore` and `PostgresAgentStore`: deployments and eval runs |
| `deploy.py` | `Deployer`, `status_of`: a draft becomes the agent's next version |
| `scorers.py` | the two protocols over `openevals` (the judge) and `agentevals` (tool calls) |
| `builtin/` | the default agents: `intake`, `spec`, `build`, `reviewer` and `approve`, whose outcomes match the default pipe; `pick-teams`, for a `jobs` step with `choose`; `read-reply`; and `planner`, which answers people in the page's Planner panel and is no step of a pipe (a worker leaves out the tools and connections a home adds to it) |
