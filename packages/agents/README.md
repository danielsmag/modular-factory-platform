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
- Model keys come from the environment (`ANTHROPIC_API_KEY`), never from `agent.yaml`.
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
| `runner.py` | the `AgentRunner` protocol, `AgentResult`, `OUTCOME:` parsing |
| `langgraph_runner.py` | `LangGraphRunner`: the only module that imports LangGraph |
| `evals.py` | `EvalRunner`, `EvalReport`, and the `Judge` and `TrajectoryChecker` protocols |
| `records.py` | an eval report as JSON: what the CLI posts and the platform stores |
| `store.py` | `AgentStore` and `PostgresAgentStore`: deployments and eval runs |
| `deploy.py` | `Deployer`, `status_of`: a draft becomes the agent's next version |
| `scorers.py` | the two protocols over `openevals` (the judge) and `agentevals` (tool calls) |
| `builtin/` | the default agents: `reviewer` and `intake`, whose outcomes match the default pipe |
