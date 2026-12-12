# Agents: folders, extending defaults, `mfactory-cli`, deploy, and the Agents UI

## Context

The platform has pipes whose steps name agents, but no place where an agent is defined, tested,
deployed or shown. This plan adds all four:

- **Default agents are managed by the app.** They ship inside a package and are never copied into
  the home.
- **The developer adds their own** in `agents/` in the home repo, one folder per agent, and can
  **extend a default** with extra prompt text and extra tools.
- **`mfactory-cli eval`** runs an agent's eval cases locally after a change. LangGraph runs the
  agent, behind a small runner interface.
- **`mfactory-cli agents deploy`** (and a Deploy button) puts an agent into the running system.
- **The web page gets an Agents menu** with two entries, Agents and Evals.

Decisions already made by the user: defaults app-managed; LangGraph in the first PR; the CLI is
named `mfactory-cli`; a deploy step; a professional Agents UI with a hover menu.

Three PRs, pausing for review between them, as with earlier plans.

**Decided after PR 2 was opened (2026-12-11): `mfactory-cli` is installed with pip, on Python 3.12 or
newer, and is not in the image or the compose file.** It runs where the developer edits the home, with
their shell's environment and their git. Where a section below says otherwise (Wiring, Not in these PRs,
Verification 3), this paragraph wins. So `mfactory-sdk`, `mfactory-core`, `mfactory-agents` and
`mfactory-cli` support Python 3.12. `mfactory-sdk` and `mfactory-cli` are published to PyPI at one version;
for now the CLI's wheel bundles core and agents (`scripts/bundle_cli.py`) instead of depending on projects
that are not published, and depends on the SDK at exactly that version. The API, connections and MCP stay
on 3.15 in the image.

## The model: draft, then deployed

| State | Where it lives | Who uses it |
| --- | --- | --- |
| Default | inside the `mfactory-agents` package | always live, changes only with a release |
| Draft | files in `<home>/agents/<name>/` | the developer and `mfactory-cli eval` |
| Deployed | a numbered snapshot in Postgres | the running system |

Editing a file changes only the draft. The system keeps using the last deployed snapshot until the
developer deploys again, so a half-edited prompt never reaches a running job. The page shows
"changed since deploy" when the draft's content hash differs from the deployed one.

Pipes do not run agents yet. Until executors exist, "deployed" means recorded as the live version
and shown in the UI; job runs will read the deployed snapshot when they arrive.

## What the developer writes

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

A tool is a typed Python function with a docstring in the agent's `tools.py`:

```python
def lookup_ticket(ticket_id: str) -> str:
    """The title and body of a ticket."""
    ...
```

Eval cases:

```yaml
pass_rate: 0.9                # default 1.0
cases:
  - name: rejects-missing-tests
    input: |
      Review this diff: ...
    expect:
      outcome: CHANGES                  # deterministic
      contains: [tests]                 # deterministic
      tools: [lookup_ticket]            # trajectory: these tools were called
      judge: Names the missing tests as the reason.   # LLM judge, only where needed
```

The CLI:

```bash
mfactory-cli agents list              # defaults and drafts, deployed version, problems
mfactory-cli agents show reviewer     # the agent after extends is merged: full prompt, tools
mfactory-cli eval reviewer            # run one agent's cases
mfactory-cli eval --changed           # only agents whose folder has uncommitted git changes
mfactory-cli agents deploy reviewer   # run evals, then deploy if they pass
mfactory-cli agents deploy reviewer --skip-evals
```

`eval` and `deploy` exit 1 when an agent is under its `pass_rate`, so both work in CI.

## Rules

- The folder name is the agent's name. `extends` names a default only (one level).
- A home agent with a default's name must have `extends`; otherwise the loader reports a problem
  that says to add `extends` or rename.
- With `extends`: `extra_prompt` appends, `extra_tools` adds, `prompt` and `tools` replace, other
  keys replace. Without `extends`: `prompt` is required and `extra_*` keys are a problem.
- An extended agent runs the default's eval cases plus its own.
- The agent ends its answer with `OUTCOME: <NAME>` when the spec declares `outcomes`.
- Model keys come from the environment (`ANTHROPIC_API_KEY` in `.env`). Never in `agent.yaml`.
- A broken agent is reported and the others still load, as pipe files do.
- **The API never imports `tools.py`.** It shows the file's text and reads function names with
  `ast`. Only the CLI's runner imports and runs the developer's code.

---

## PR 1: agents package, LangGraph runner, `mfactory-cli eval`

### New `packages/agents` (`mfactory_agents`)

Dependencies: `mfactory-core`, `pyyaml`. Everything that runs an agent is an extra
(`mfactory-agents[run]`: `langgraph`, `langchain-anthropic`, `openevals`, `agentevals`) so the API
can read agents without installing it. LangGraph resolves on the repo's Python 3.15
(langgraph 1.3.1, langchain-anthropic 1.9.0).

| File | Holds |
| --- | --- |
| `model.py` | `AgentSpec`, `AgentSet` (agents + problems), `AgentError(FactoryError)`; frozen dataclasses |
| `schema/agent.schema.json`, `schema/cases.schema.json` | checked with `mfactory_core.jsonschema_lite` |
| `loader.py` | defaults from package resources, drafts from the home; merges `extends`; content hash |
| `builtin/reviewer/`, `builtin/intake/` | two defaults: `agent.yaml`, `prompt.md`, `evals/cases.yaml`; outcomes match `pipes/builtin/default.yaml` |
| `tools.py` | tool names by `ast` (safe); loading the functions (runner only) |
| `runner.py` | `AgentRunner` protocol and `AgentResult(text, outcome, tool_calls)` |
| `langgraph_runner.py` | `LangGraphRunner`: the only module that imports LangGraph |
| `evals.py` | `EvalCase`, `Expectation`, `Judge` protocol, `EvalRunner`, `EvalReport` |

```python
class AgentRunner(Protocol):
    """Runs one agent on one input."""

    def run(self, agent: AgentSpec, text: str) -> AgentResult: ...


class EvalRunner:
    def __init__(self, runner: AgentRunner, judge: Judge) -> None: ...

    def evaluate(self, agent: AgentSpec) -> EvalReport: ...
```

**Who does the eval** (decided by the user): LangGraph only runs the agent. Our `EvalRunner` loops
over the cases, does the `outcome` and `contains` checks itself, computes the pass rate and builds
the report. The `judge` check uses `openevals` (its LLM-as-judge scorer) and the `tools` check
uses `agentevals` (trajectory match), each wrapped in a small adapter behind the `Judge` and
trajectory protocols, so the libraries are imported in one module. Both join the `langgraph`
extra, renamed `mfactory-agents[run]`. Their APIs and Python 3.15 support are confirmed against
the installed packages first; if one does not install, that check is written by hand behind the
same protocol. No LangSmith account is needed.

`LangGraphRunner` builds a tool-calling agent from the spec (model through `init_chat_model`, the
merged prompt, the loaded tool functions), invokes it once, and reads the final text and tool
calls from the messages. The exact constructor is confirmed against the installed 1.3.1 package
before writing it.

### New `packages/cli` (`mfactory_cli`)

Console script `mfactory-cli = "mfactory_cli.__main__:main"`, `argparse` (the components plan
turned Click down). `main` is the composition root: it finds the home, builds the loader, runner
and judge, and passes them to the command, so tests pass fakes. Depends on
`mfactory-agents[run]`.

### Reused from core

- `find_home` in `packages/core/src/mfactory_core/home.py`.
- `parse` in `packages/core/src/mfactory_core/pipes/yaml_format.py` (safe loader, duplicate-key
  check, line and column in errors).
- `jsonschema_lite.validate`, as `pipes/schema.py` uses it.
- `FactoryError` in `errors.py`; the loader shape of `pipes/loader.py`.

### Wiring

- Root `pyproject.toml`: workspace members, ruff `src`, pyright `extraPaths`.
- `tests/test_layout.py`: add `agents` and `cli` to `PACKAGES`; each gets a `README.md`.
- ~~`Dockerfile`: also sync `mfactory-cli` into the image.~~ Superseded: the CLI is installed with pip.
- ~~`deploy/docker-compose.yaml`: a `mfactory-cli` service under `profiles: [tools]`.~~ Superseded: PR 1
  added it, and the pip change removed it.
- `home_starter/agents/_example/`: one example folder, skipped by the loader because of the `_`.
- `docs/components-plan.md`: D1 becomes "LangGraph inside an agent run only; pipes stay the one
  workflow engine".

---

## PR 2: deploy

Deploy does not upload files. The API already has the home mounted, so it reads the draft itself:

```
POST /api/v1/agents/{name}/deploy          body: {"eval_run": 12} or {}
```

The API loads the draft, refuses it if it has problems (409 with the problems), and stores a
snapshot. The CLI and the page's Deploy button call the same route, so there is one way in.

### Database (migration `0002_create_mfactory_agents.py` in core's `db/migrations/versions/`)

| Table | Columns |
| --- | --- |
| `mfactory_agent_deployments` | `id`, `name`, `version` (per name, from 1), `content_hash`, `spec` (JSON: merged prompt, model, tools, outcomes, extends), `files` (JSON: path to text), `eval_run_id` (nullable), `deployed_at` |
| `mfactory_eval_runs` | `id`, `agent`, `content_hash`, `model`, `passed`, `total`, `pass_rate`, `required_rate`, `cases` (JSON: per case the checks, output text, tool calls, judge reason), `source` (`cli`), `started_at`, `seconds` |

### Code

- `packages/agents/src/mfactory_agents/store.py`: `AgentStore` protocol and `PostgresAgentStore`
  (psycopg, as `packages/connections/src/mfactory_connections/stores/postgres.py`).
- `packages/api/src/mfactory_api/routes/agents.py`, built as `agents_router(loader, store)` and
  added to `Container` in `container.py` beside `connections_routes`:

| Route | Answer |
| --- | --- |
| `GET /api/v1/agents` | every default and draft: kind, settings, deployed version, status, last eval, problems |
| `GET /api/v1/agents/{name}` | settings, merged prompt (default part and extra part separate), files with text, tool names, eval cases, deployments |
| `POST /api/v1/agents/{name}/deploy` | a new deployment |
| `GET /api/v1/evals`, `GET /api/v1/evals/{id}` | eval runs, and one run with its cases |
| `POST /api/v1/evals` | the CLI posts a finished run |

- Writes need `X-Requested-By: mfactory`, reusing `_require_write_header` from
  `routes/connections.py` (moved to a shared module).
- CLI: `eval` posts its report when the API answers (`--no-report` to skip; a platform that is not
  running is a warning, not a failure). `agents deploy` runs evals, posts the run, then deploys
  with its id. The API URL is `MFACTORY_API_URL`, default `http://127.0.0.1:4747`; the compose
  service sets it to `http://mfactory-api:4747` and that host name joins
  `MFACTORY_API_ALLOWED_HOSTS` (it resolves only inside the compose network).

---

## PR 3: the Agents UI

### Menu

One **Agents** entry in the sidebar's Setup group, in `web/src/components/Sidebar.tsx`. Hovering
it, or focusing it with the keyboard, opens a small flyout with two links:

```
  Projects
  Pipelines
  Agents      ▸ ┌──────────┐
  Planner       │ Agents   │
  Settings      │ Evals    │
                └──────────┘
```

- Plain CSS (`:hover` and `:focus-within`) in `web/src/styles/dashboard.css`; no library.
- Works with the sidebar collapsed (the flyout opens beside the icon) and in the narrow layout
  (the two links show inline).
- Clicking Agents itself goes to `#/agents`. The entry is marked current on both pages.

### Agents page (`#/agents`, `web/src/views/agents.ts`)

A table, filtered by the top bar's search box:

| Name | Kind | Model | Tools | Status | Last eval | Deployed |
| --- | --- | --- | --- | --- | --- | --- |
| reviewer | Extends `reviewer` | claude-sonnet-5-5 | 3 | Changed since deploy | 9/10 · 2h ago | v3 · yesterday |
| intake | Default | claude-opus-5-5 | 0 | Live | 6/6 | app v0.21.0 |
| ticket-triage | Custom | claude-opus-5-5 | 1 | Not deployed | none | none |

- Status badges: Live, Changed since deploy, Not deployed, Problem (with the loader's message).
- A problems banner above the table for broken drafts, like the home-problems banner in
  `web/src/views/projects.ts`.
- Empty state for a home with no drafts: the two-file snippet for extending a default.

### Agent page (`#/agents/<name>`)

Header: name, kind badge, status, and a **Deploy** button (disabled with the reason when the draft
has problems or nothing changed; a default shows "Managed by the app" instead). Tabs:

| Tab | Shows |
| --- | --- |
| Overview | every setting: model, outcomes, tools, limits, extends, folder, content hash, deployed version and time |
| Prompt | the merged prompt; for an extended agent the default's part and the extra part are labelled |
| Code | the folder's files on the left (`agent.yaml`, `prompt.md`, `tools.py`, `evals/cases.yaml`), the chosen file on the right with line numbers |
| Evals | the cases, and this agent's runs with pass rate |
| Deployments | version history: version, hash, eval result, time |

### Evals page (`#/evals`, `web/src/views/evals.ts`)

A table of runs (agent, pass rate, passed/total, model, duration, when). A run's page lists each
case with pass or fail, every check and why it failed, the agent's answer, the tools it called,
and the judge's reason.

### Reused from the web app

- `codeView` and `isYaml` in `web/src/lib/code.ts` for the Code tab; `el` in `web/src/lib/dom.ts`.
- The fetch-and-state pattern, `WRITE_HEADERS` and error handling of
  `web/src/views/connections.ts`; the files-sidebar pattern of `web/src/views/pipelines.ts`.
- Routes are registered in `web/src/legacy/dashboard.ts`, where the other views are.

---

## Not in these PRs

- Running evals from the page (it needs a worker and the model key on the server); the page shows
  runs the CLI posted.
- Pipes resolving a step's `agent:` and running agents in a job (executors).
- MCP tools for agents; agents in a project repo's `factory/agents/`.
- ~~Publishing `mfactory-cli` to PyPI: it ships in the image.~~ Superseded: it is published to PyPI.

## Tests (few, per the user's preference)

- PR 1, `tests/test_agents.py`: one test through `mfactory_cli.__main__.main` with a fake runner
  and judge (an extended default and a custom agent in a temp home: merged prompt and tools, the
  default's cases plus the home's ran, the report, exit 1 on a failing case); one for the extends
  rules reported as problems.
- PR 2, `tests/test_api.py`: one test with an in-memory `AgentStore` swapped into the container:
  list, deploy, "changed since deploy" after an edit, deploy refused for a broken draft, and a
  write without the header refused.
- PR 3: no unit tests; checked in the browser.

## Verification

1. `make check` after each PR; `npm run typecheck` in `web/` for PR 3.
2. PR 1, in the sandbox home (`~/main/personal/projects/mfactory-sandbox`) with
   `ANTHROPIC_API_KEY` set: `agents list` shows the two defaults; `eval reviewer` passes against a
   real model; add `agents/reviewer/` with `extends`, an `extra.md` and one tool, then
   `agents show reviewer` prints the merged prompt and `eval --changed` runs only that agent;
   break the extra prompt and see exit 1.
3. PR 2, `make image` and `docker compose -p mfactory-e2e up -d` on another port, then the pip-installed
   CLI with `MFACTORY_API_URL` set to that port: `mfactory-cli agents deploy reviewer` stores version 1;
   edit the prompt and `GET /api/v1/agents` reports "changed since deploy"; deploy again for
   version 2.
4. PR 3, headless Chrome screenshots (scratch API plus Vite on 5179): the flyout on hover and on
   keyboard focus, with the sidebar open and collapsed; the table; each tab of an agent; a failed
   eval run; light and dark themes.
