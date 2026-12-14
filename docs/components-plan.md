# Components plan

Status: Proposed | Baseline: modular-factory `master` @ `e4cd91b` (v0.53.0), written 2026-11-30 | Extends the
[Hub implementation plan](https://github.com/danielsmag/modular-factory/blob/master/docs/hub/implementation-plan.md) (rev. 2). It does not replace it.

## 1. Purpose

This plan collects every component proposed for the factory's next stage and places each one
against what already exists, the Hub plan's roadmap and the ADRs:

- a pipes folder, like Airflow's DAG folder, where a pipe is written in YAML or in Python
- declarative contracts and rules between steps
- custom steps that run Python code
- executors that run agent steps (Claude Code and others)
- a handoff between developers (shared job state, `take` / `release`)
- an MCP server, a Claude Code plugin, and later a VS Code extension
- an "Ask Claude" panel in the dashboard
- access for non-engineers (remote MCP, roles)
- a Hub: FastAPI, PostgreSQL, workers, queue, sandbox, webhooks, auth
- evaluation from the CLI, with MLflow as an optional backend
- LangGraph, Click and a new frontend stack, which were also proposed

Each component gets its state today, where it lands, what triggers it, and how it is accepted.
Several proposals conflict with binding principles. §5 lists those as decisions for the
maintainer, with a recommendation each.

## 2. Ground rules

The Hub plan's principles (§2 there) bind every component here. Four of them shape this plan
most:

1. **Core stays standard library plus PyYAML** (Principle 8). A component that needs a
   third-party package lives outside Core, as a separate package or an optional extra.
2. **No second workflow engine** (Principle 8). The engine in `engine.py` owns routing, `max`
   limits and human steps.
3. **Enforcement lives in trusted CI and provider controls** (Principle 3). A new surface (MCP,
   panel, extension) never becomes a way around a human step's `who` rules.
4. **Untrusted input is data** (Principle 4). Issue text, job files and model output reach every
   new surface as quoted data. Nothing reached through them gets authority.

[ADR 0007](https://github.com/danielsmag/modular-factory/blob/master/docs/adr/0007-g1-decision-record.md) is accepted: **do not build the Hub yet.** So this
plan has two halves. Phase A works on Core and the walking skeleton, with no new service.
Phase C (the Hub) starts only when a G1 trigger fires, and then only with the part that trigger
needs.

## 3. Architecture

One Core and several ways in. All rules live in Core. A surface only calls it.

```text
                  ┌──────────────────────── Core (stdlib + PyYAML) ───────────────────────┐
                  │ pipes · engine · contracts · rules · python steps · state · telemetry │
                  └──────────────┬─────────────────────────────────────────┬──────────────┘
                                 │ CLI (`mfactory …`)                      │ EventSink
      ┌──────────────┬───────────┼──────────────┬───────────────┐          │
 Claude Code    MCP (HTTP)    Dashboard     GitHub Actions   Hub (Phase C) │
 Cursor, Codex  plugin        + Ask panel   (skeleton)       FastAPI, PG,  ├─► local JSONL
 (skill)                                                     workers, MCP  └─► exporters
                                                             over HTTP         (Hub, MLflow)
```

## 4. Component inventory

State: **exists**, **partial**, **planned** (in the Hub plan), **new** (proposed here).

| # | Component | What it is for | State today | Lands in | Trigger or gate |
| --- | --- | --- | --- | --- | --- |
| 1 | Pipes and engine | Steps, edges, `max`, human steps | **exists** (`engine.py`, `pipelines.py`, `graph.py`, `pipe.schema.json`) | none | none |
| 1a | Pipes folder, YAML or Python | Pipes found in `factory/pipes/`, written as YAML or as Python that builds the same pipe | **exists** in this repository (v0.4.0, graph checks in v0.5.0) | A0 | D8 |
| 2 | Contracts and rules | Typed hand-offs between steps; `requires` / `ensures` checks | **partial**: hard-coded in `engine.py` (`_intake_done`, `_require_clean`) | A1 | none |
| 3 | Python steps | A step that calls a Python function and returns an outcome | **new** (`checks` runs shell commands, PASS/FAIL only) | A2 | none |
| 4 | Shared job state | Job state that survives a human wait and moves between machines | **partial**: `factory-state` branch in the skeleton ([ADR 0006](https://github.com/danielsmag/modular-factory/blob/master/docs/adr/0006-build-vs-buy.md)) | A3 | none |
| 5 | Developer handoff | `take` / `release`, holder shown, progress pushed | **new** | A3 | none |
| 6 | Atomic job numbers | No two jobs get the same number | **gap** (ADR 0006, cost 5) | A3 | none |
| 7 | MCP server | Claude Code, Cursor and Codex call the factory as tools | **partial**: tools at the API's `/mcp` (`packages/mcp`): read tools, job tools and `report_outcome`; `take`, `release` and `answer` wait for login | A4 | D3 (decided) |
| 8 | Claude Code plugin | Skill, agents, hooks and MCP in one install | **partial**: `sync` generates `.claude/` files | A5 | none |
| 9 | Evals from the CLI | `mfactory eval`: datasets from job history, contract and decision scorers | **new** | A6 | none |
| 10 | MLflow exporter | Optional backend for traces, eval runs and prompt versions | **new** | A6 | D2 |
| 11 | Ask Claude panel, read-only | Questions about jobs in the dashboard | **new** | A7 | D6 |
| 12 | Executors | Core or a driver starts agents itself, per step | **partial**: the sandbox service, workspaces and the `build` agent are in ([ADR 0005](adr/0005-executors.md)); approach B in the [S1 inventory](https://github.com/danielsmag/modular-factory/blob/master/docs/hub/s1-adapter-headless-inventory.md) | B1 | D7 |
| 13 | Headless runner | Jobs run with no laptop on | **exists**: skeleton S2 on GitHub Actions | B | none |
| 14 | Hub API | FastAPI, `/api/v1`, OIDC, roles | **planned** (Hub plan P1) | C1 | G1 trigger |
| 15 | Database | PostgreSQL + SQLAlchemy + Alembic | **planned** (P1) | C1 | G1 trigger |
| 16 | Event ingestion and team views | Exporter, `/events/batch`, team dashboard | **planned** (P2) | C2 | G1 trigger |
| 17 | Team policies | Pinned, approved profiles | **planned** (P3) | C3 | G1 trigger |
| 18 | Claims, leases, quotas | Atomic coordination with server-clock leases | **planned** (P4) | C4 | G1 trigger |
| 19 | Remote MCP + office roles | Non-engineers use the factory from Claude, Slack or Teams | **new** | C5 | G1 trigger, D3 |
| 20 | Webhooks / GitHub App | Events into the factory, bot identity | **partial**: Actions triggers in the skeleton; the platform can sign in as a GitHub App (`github_app` connection); a polling scheduler turns labelled issues into jobs | C6 | G1 trigger |
| 21 | Workers, queue, sandbox | Durable headless execution with isolation | **planned** (P5) | C7 | ADR 0006 "not decided", D4 |
| 22 | Notifications | "Spec waits for you", "job escalated" | **partial**: a job from an issue comments on it when it needs a person and when it ends, and the author answers there | C8 | G1 trigger |
| 23 | Ask panel, confirmed actions | Claude proposes, a person confirms | **new** | C9 | D6 |
| 24 | VS Code extension | Board and buttons in the editor | **new** | D | demand |
| 25 | LangGraph | Runs one agent: a tool-calling loop | **decided** (2026-12-10): inside an agent run only | agents plan PR 1 | D1 (decided) |
| 26 | Click | CLI framework | **removed** (2026-12-10): the platform runs in Docker | A0 | D5 (decided) |
| 27 | New frontend stack | React/TS for the Hub UI | **new** | only if reuse fails | Hub plan P2 |

## 5. Decisions for the maintainer

Each decision needs an ADR before its component starts.

**D1: LangGraph.** It conflicts with "no second workflow engine". The engine already does
routing, edge limits, skipping and human steps, and the skeleton already resumes jobs across
runners. LangGraph would add a Postgres checkpointer and graph tooling, at the cost of a second
source of truth for a job's step. *Recommendation:* do not adopt it. If it is ever wanted,
prototype it outside Core as a compiler from pipe YAML to a graph, and keep `engine.py` as the
authority.
*Decided (2026-12-10): LangGraph runs one agent inside an agent run, and nowhere else.* It lives in
`packages/agents` (`langgraph_runner.py`, the only module that imports it) behind an `AgentRunner`
protocol, as the `run` extra, so the API reads agents without installing it. Pipes stay the one
workflow engine: a job's step is never a LangGraph state, and there is no LangGraph checkpointer.

**D2: MLflow.** Telemetry v1 already records structured events (`telemetry/`, `docs/telemetry.md`).
A second tracing system would split the evidence. *Recommendation:* add MLflow only as an
exporter behind `EventSink`, in an optional extra, off by default. Eval results are written
locally first; MLflow, Langfuse or LangSmith can then read them. Telemetry stays fail-open
(Principle 2).

**D3: Third-party packages for MCP, FastAPI and others.** Core must stay standard library.
*Recommendation:* implement the stdio MCP server in Core with the standard library. It is
JSON-RPC over stdin and stdout with a small set of methods, so it needs no SDK. The Hub (FastAPI,
SQLAlchemy, the `mcp` SDK for HTTP) is a separate `hub/` package, as the Hub plan already says.
*Decided (2026-12-10): the official `mcp` SDK, in `packages/mcp`, served over streamable HTTP by
`mfactory-api` at `/mcp`.* The platform runs in Docker and has no CLI (D5), so a stdio server
would need `docker compose exec`; the API is already running and already checks the host. Core
does not import the SDK.

**D4: Durable execution.** ADR 0006 leaves this open on purpose. *Recommendation:* keep it open.
When a measured need appears, compare Temporal, DBOS and Hatchet with a Postgres `SKIP LOCKED`
queue, as ADR 0006 says. No Redis or Celery without a measured need.
*Applied (2026-12-12, [ADR 0001](adr/0001-jobs-engine.md)): the worker claims jobs from PostgreSQL with
`FOR UPDATE SKIP LOCKED`.* Temporal, DBOS and Hatchet are still not needed.

**D5: Click.** *Decided (2026-11-30): use Click for the `mfactory` CLI. Replaced (2026-12-10): no
CLI.* The platform runs as Airflow 3 does in Docker: the `ghcr.io/danielsmag/mfactory` image, and
the `docker-compose.yaml` each release attaches. Each component is a compose service with its own
console script (`mfactory-init`, `mfactory-api`; the MCP tools are served by `mfactory-api`, D3). Admin actions go to the
web page or MCP tools. The `mfactory …` commands in the Phase A items below were removed with
`packages/cli`.

**D6: The dashboard's "changes nothing" guarantee.** `docs/design.md` says the dashboard has no
route that writes. *Recommendation:* the Phase A panel only reads, and adds one POST route that
reads job files and calls the model, so the guarantee holds in substance. Document the new route.
Confirmed actions (C9) break the guarantee deliberately: they come only with the Hub, behind a
setting that is off by default, and run through the same checks as `mfactory answer`.

**D7: Executors (Core starts agents).** Today the host tool's session runs the skill and starts
the agents; Core never does (S1 inventory). An executor is S1's approach B. The inventory says to
build B only if approach A proves unreliable. *Recommendation:* keep approach A. Start B1 only
for a measured reason: A unreliable headless, typed structured output needed per step, or per-step
spend caps that the host tool cannot give.
*Superseded for deployed agents (2026-12-12, [ADR 0001](adr/0001-jobs-engine.md)):* the
`mfactory-worker` service runs a step's deployed agent once, with LangGraph. Steps that need a checkout
(`build`, `checks`, `merge`, `verify`) have no executor yet; their outcome is reported by hand.
*Decided for those steps (2026-12-14, [ADR 0005](adr/0005-executors.md)):* `build` is a platform agent run
with LangGraph on the user's own model and key, and the repository's code runs in a separate `mfactory-sandbox`
service that holds no secret, never in the worker. The sandbox service, the worker's workspaces and the `build` agent
(a default agent with `workspace: write`, committing to the job's branch and opening a draft pull request) are built;
checks, merge and verify follow.

**D8: Pipes written in Python.** Airflow finds DAGs written in Python in one folder. Users want the
same here: YAML or Python, side by side in `factory/pipes/`. A Python pipe file is code, and loading
it runs that code, so it touches Principle 4. Airflow's main pain is that finding DAGs means running
them in the scheduler's process, where top-level code is slow, can do anything, and breaks loading.
*Recommendation:* allow Python pipe files under five rules.

1. A Python file only *builds* a pipe. It produces the same declaration a YAML file holds, checked
   against the same `pipe.schema.json`, and run by the same engine. Routing at run time stays with
   the engine and step outcomes, so there is still one workflow engine.
2. Each file loads in its own subprocess (`python -I`), with no inherited environment (so no
   secrets) and a time limit. A crash, a hang or noise on stdout breaks only that file. Network
   limits come with the sandbox (C7).
3. Pipes load only from the base branch in the main checkout, never from a job's worktree, which
   agents edit. Otherwise an agent could rewrite its own pipe, or run code through it.
4. Results are cached by the file's content hash, so a file runs again only when it changes.
5. Every resolved pipe has a digest. A job records the digest of the pipe it started with (A3), so
   editing a pipe does not change jobs already running.

**D9: The engine in this repository.** This repository loads pipes (A0) but nothing runs them:
`engine.py`, job state and job files exist only in modular-factory, and A1, A2 and A3 change that
engine. *Recommendation:* port the engine and job state as they are, into `packages/core` and
`packages/store`, with modular-factory's characterization tests copied first so the port is proven
to behave the same. Porting is not rewriting: routing, `max` limits and human steps keep their
behaviour. The alternative, calling modular-factory's engine from here, is faster now but leaves two
codebases sharing one set of rules.
*Decided (2026-12-12, [ADR 0001](adr/0001-jobs-engine.md)): a new small engine, not a port.* The old
engine is mostly worktrees, `gh`, trackers and local job files, which the platform does not use. Its
routing rules are kept in `mfactory_core.jobs.engine`; job state is in PostgreSQL. Plan:
[jobs-plan.md](jobs-plan.md).

## 6. Phases

Each item is a separate reviewable PR or a small series. Every PR keeps Local Mode working with no
network, and the existing tests pass without changed assertions.

### Phase A: Core, no new service (now)

#### A0: Pipes folder, YAML or Python

Shipped in v0.4.0 (pull request #7); the graph checks and the banner in v0.5.0 and v0.6.0 (#11, #15). In
`packages/core/src/mfactory_core/pipes/`. Ports modular-factory's `pipelines.py`,
`jsonschema_lite.py`, `pipe.schema.json` and the built-in `default` pipe, without the 0.32.0 layout
and the `factory.toml` steps that only old projects need.

- [x] One model: `Pipeline`, `Step`, `Edge` (frozen dataclasses). Both file formats produce the same
      declaration, and one resolver turns it into a `Pipeline`.
- [x] Discovery: every `*.yaml`, `*.yml` and `*.py` directly in `factory/pipes/` (a setting can move
      it). A file whose name starts with `_` or `.` is skipped, so shared helpers can sit next to
      the pipes. A pipe's name is its key, not the file name. A name declared twice is an error that
      names both files, whatever their formats.
- [x] YAML as today: a safe loader with YAML 1.2 booleans, a key given twice refused, the schema check,
      `extends` (another pipe or `factory:default`) merged step by step, loops in `extends` reported.
- [x] Python: `with Pipe(...)` registers a pipe, as `with DAG(...)` does; `agent`, `human`, `step` and
      `override` add steps; `.on(OUTCOME, target, max=N)` adds edges. Standard library only.
      `python(...)` steps arrive with A2.
- [x] Python files load under the D8 rules: subprocess, no environment, time limit, content-hash cache.
      `factory/` is on the import path, so a pipe file can import `factory/steps/` and its helpers.
- [x] A broken file is reported and the other files still load.
- [x] Every resolved pipe has a `digest`, and any pipe can be printed as YAML, so a Python pipe can be
      reviewed in the same form as a YAML one.
- [x] `mfactory pipes list|validate|show` in `packages/cli` (Click, D5). `validate` exits 1 on any
      problem, so a project's CI can run it.
- [x] `mfactory init` writes `factory/factory.toml`, `factory/factory.local.toml` (git-ignored),
      `factory/pipes/` with a YAML starter pipe and a Python example, and `factory/steps/`. It never
      overwrites a file, so running it again only puts back what is missing.
- [x] Settings in `factory/factory.toml`, layered: defaults, then `factory.toml`, then
      `factory.local.toml`, then `MFACTORY_<SECTION>_<KEY>` environment variables. An unknown key or a
      wrong type is an error naming the file. `mfactory settings [show|get|set]` shows where each value
      comes from, and `set` edits one line and checks the file before writing.
- [x] The graph checks from modular-factory's `graph.py`: an edge to a step that does not exist, a step
      nothing can reach, an `escalate_to` that is not an enabled human step, a `start` that names no
      step.
- [x] The dashboard banner for broken pipe files.
- Acceptance: the built-in pipe loads unchanged; a YAML pipe and the same pipe in Python get the same
  digest; a Python file that hangs, crashes or prints is reported and the others load; a pipe file
  cannot read the parent's environment.

#### A1: Contracts and rules

- [ ] Add optional `output`, `input`, `requires` and `ensures` keys to agent steps in
      `pipe.schema.json`.
- [ ] Define contracts as data the standard library can check: the header fields an output file
      must have, with allowed values. `jsonschema_lite.py` already exists for this.
- [ ] Move the checks in `_intake_done` (DECISION, RISK, SURFACES) and `_require_clean` into a
      rules registry. Built-in rules keep their current refusal messages word for word.
- [ ] Load-time check: every outcome a contract allows has an `on` edge, and every `on` key is an
      outcome the contract allows. Every `input` is some step's `output`. `doctor` reports a mismatch.
- [ ] A violation goes back to the same step with the messages as feedback, up to a limit, then to
      `escalate_to`. This uses the existing edge counting in `Factory._move`.
- Acceptance: today's pipes behave the same; a mismatched contract fails `doctor`; a rule violation
  reaches the agent as feedback, then escalates when the limit runs out.

#### A2: Python steps

- [ ] New step type `python` with `call: module:function`, `args`, `timeout_minutes` and `retries`.
- [ ] Load step code from the **base branch in the main checkout**, never from the job's branch,
      which agents edit. Pass the worktree in as a path.
- [ ] Run each call in a subprocess: context in as JSON (job, issue, branch, base, worktree, earlier
      outputs, config), result out as JSON (outcome, data). A timeout or crash ends only the step.
- [ ] The outcome must be an `on` key; contracts and `ensures` rules apply as for agent steps.
- [ ] Secrets come from the environment, never from `args`.
- [ ] `doctor` and `sync` check that `call` resolves on the base branch.
- Acceptance: a python step can branch by its outcome, pass data to a later step, time out cleanly,
  and cannot be changed by a commit on the job's branch.

#### A3: Shared state and developer handoff

Builds on the `factory-state` branch carrier (ADR 0006).

- [ ] Make job numbers atomic across issues: allocate the number with a compare-and-swap push to
      the state branch, and retry on rejection.
- [ ] Save state with compare-and-swap: a save names the state commit it read and fails if another
      save came first.
- [ ] `mfactory take <job>` and `mfactory release <job>`. A take records the holder, machine and time
      in the job history. A holder that stopped heartbeating shows as **stale**. Per ADR 0004 a stale
      job is never transferred automatically: `take` on a stale job is an explicit, recorded act.
- [ ] During a build, push work-in-progress commits and `progress.md` at safe points, so a takeover
      continues the build instead of starting it again. The skeleton showed a resume from a saved
      build report works (ADR 0007, issue #12).
- [ ] Show the holder and staleness in `mfactory queue` and the dashboard.
- Acceptance: two checkouts on two machines take turns on one job without losing work; two
  simultaneous takes produce one holder; two issues created together get different numbers.

#### A4: MCP server

- [x] The API serves MCP over streamable HTTP at `/mcp`, with the official SDK in `packages/mcp`
      (D3). It answers only the allowed hosts, and refuses another site's `Origin`.
- [x] Read-only tools over what exists now: `list_projects`, `list_pipes`, `show_pipe`,
      `read_project_file`, `list_connections` (never values).
- [x] File text is returned as quoted data.
- [x] Job tools: `list_jobs`, `job_status`, `read_job_file`, with file text fenced as data, and
      `report_outcome`, the first write tool. It refuses a step that waits for a person, because `who`
      is not enforced without a login.
- [ ] `take`, `release` and `answer`, once there is a login. `answer` runs the same `who` checks as
      every other way to answer.
- [ ] The plugin (A5) points at `/mcp`.
- Acceptance: Claude Code, Cursor and Codex list the tools and call them; an `answer` from someone
  `who` does not allow is refused exactly as on the CLI.

#### A5: Claude Code plugin

- [ ] Package what `sync` generates (the skill, agents, hooks) and the MCP server as a plugin, with a
      marketplace entry in this repository.
- [ ] A hook renews the job's heartbeat while an agent works.
- [ ] Decide what stays generated per project (models, rules and tools from `factory.toml`) and what
      the plugin ships.
- Acceptance: a fresh checkout installs the plugin and runs a job; `sync` and the plugin do not
  write conflicting files.

#### A6: Evals from the CLI

- [ ] `mfactory eval dataset create --from-jobs`: inputs from past jobs, with the human decisions
      (APPROVE, CHANGES, REJECT, reviewer verdicts) as labels.
- [ ] `mfactory eval run --role <step>`: role-level runs with scorers for contract validity,
      agreement with the human decision, and rule violations. Several trials per case.
- [ ] `mfactory eval compare` and `mfactory eval gate --baseline <ref>`, for CI on PRs that change
      `core/roles/*.md` or model settings.
- [ ] Print the expected cost before a run; record cost per completed job, not per call.
- [ ] Results written locally first. Optional MLflow exporter (D2).
- [ ] Later levels: step-level (`build` on a fixed snapshot in a sandbox) and pipeline-level (whole
      pipe against the GitHub stand-in in `tests/`).
- Acceptance: a prompt change can be compared with `master` on a held-out set, and CI can block a
  change that scores worse.

#### A7: Ask Claude panel, read-only

- [ ] A side panel in `web/`, aware of the job and file that are open.
- [ ] One POST route that streams the answer. The server holds the API key, as it holds the Jira
      token. The page still loads nothing from elsewhere.
- [ ] Read-only tools only: list jobs, read job files, read activity.
- [ ] Replies render through `markdown.js` and `el()`, never as markup from text.
- [ ] Still `127.0.0.1` only; off unless an API key is configured.
- Acceptance: the panel answers questions about a job; no code path from the panel changes state.

### Phase B: Walking skeleton follow-ups

The open checks in ADR 0007 ("Accepted gaps") and the walking skeleton's "Still to do" come first.
This plan adds one item:

- [ ] **B1: Executors** (D7), only for a measured reason. An `executor` key per agent step:
      `host` (today's behaviour, default), `claude-code` (headless `claude -p` with
      `--output-format json`, `--json-schema` from the step's contract, `--max-budget-usd`,
      `--allowedTools` from the step's `tools`), and `api` for steps that need no tools. A
      `PreToolUse` hook keeps writes inside the worktree. Pushing, PRs and merging stay in Core.
      Autonomous runs use an API key; Anthropic's terms do not allow products built on Claude Code
      to offer claude.ai login.
      *Taken a different way (2026-12-14, [ADR 0005](adr/0005-executors.md)):* the LangGraph agent is the one
      executor for now, and the only executor key is the agent's own `workspace`. A `claude-code` executor is
      still open.

### Phase C: Hub (only when a G1 trigger fires)

C1 to C4 and C7 are the Hub plan's P1 to P5. They are not repeated here. Start with only the part the
fired trigger needs (ADR 0007).

- [ ] **C5: Remote MCP and office roles.** MCP over HTTP inside the Hub, behind OIDC. Tools filtered
      by role: viewers read; authors and maintainers `answer` where `who` allows; developers also
      `take` and `release`. An admin adds it once as a custom connector in the organization's Claude
      settings.
- [ ] **C6: GitHub App and webhooks.** Bot identity and installation tokens instead of workflow
      tokens; signed webhooks for labels, comments and reviews into the queue. This removes the
      `FACTORY_OPERATOR` workaround (walking skeleton finding 1).
- [ ] **C8: Notifications.** Slack or Teams, email, and GitHub comments, from human-step events.
- [ ] **C9: Ask panel with confirmed actions** (D6). Claude proposes through a `propose_action` tool;
      the page shows a card; a person confirms; the Hub runs it with that person's identity and the
      same checks as `mfactory answer`.
- Isolation for C7 is set by the Hub plan §4.4: ephemeral sandbox, short-lived project-scoped
  credentials, restricted network, no developer home directory or Docker socket, time and memory
  limits.

### Phase D: Later

- VS Code extension: a job board, holder and lease in the status bar, Take / Release / Approve
  buttons. Work is handed to Claude Code in a terminal at the job's worktree. Start it only if the
  dashboard and MCP do not meet the need.
- V3 to V5 stay as the Hub plan's intent (§4.5). V5's improvement proposals use the eval gate from A6.

## 7. Packages

The uv workspace under `packages/`; each package's README says what it holds.

```text
packages/sdk/          what pipe and project files import (mfactory.sdk), on PyPI
packages/core/         settings, pipes, the jobs engine and job store, the platform database (Alembic)
packages/connections/  saved connections and their stores
packages/agents/       agents: defaults, drafts, evals, deployments; LangGraph only in the `run` extra
packages/api/          mfactory-api: the web page's routes and /api/v1
packages/mcp/          the MCP tools, served by the API at /mcp
packages/cli/          mfactory-cli, the developer's tool for evals and deploys, on PyPI
packages/worker/       mfactory-worker: runs deployed agents for jobs (jobs plan, PR 2)
packages/scheduler/    mfactory-scheduler: turns labelled GitHub issues into jobs (ADR 0002)
web/                   the web page
```

## 8. Testing

- Every PR: the existing suite, Local Mode with no network, and the telemetry tests with telemetry
  on and off.
- A0: the same pipe in YAML and Python gives one digest; a Python file that hangs, crashes, prints
  or reads the environment is contained.
- A1, A2: characterization tests first, so today's pipes are proven unchanged before the refactor.
- A3: race tests with two processes and two clones against a local bare repository standing in
  for the remote.
- A4: an MCP client test over HTTP through the API; refusal tests for `who`.
- A6: the eval runner uses a fake model in tests; real model calls only on request, with the cost
  shown first.
- A7: Playwright tests in the style of the existing dashboard tests; a test that the panel's route
  writes nothing.
- Phase C: the Hub plan's §9 gates.

## 9. Open questions

1. Should contracts stay header lines in Markdown files, as today, or become JSON next to the file?
   Headers keep files readable; JSON makes typed hand-offs simpler.
2. Do python steps run on the runner itself, or in the same sandbox as agents once C7 exists?
3. How long a heartbeat gap makes a holder stale on the state branch, given no server clock (ADR 0004)?
4. Does the plugin replace `sync`'s generated files for Claude Code, or sit next to them?
5. Which model and effort should the Ask panel default to, and who pays: one project key, or a key
   per developer?
6. Should `factory/pipes/` allow subfolders, and should a pipe's name then include the folder?
   It is flat for now, as in modular-factory.

## 10. Next tasks

Updated 2026-12-14. Done: the Phase A skeletons (#5); A0 pipes, `factory.toml` settings, the graph checks
and the problems banner (#7, #11, #15); home and projects; connections; A4's MCP server and read tools
(#54); agents with evals and deploys ([agents-plan.md](agents-plan.md), v0.22.0 to v0.24.1); the jobs plan
([jobs-plan.md](jobs-plan.md)): the engine, store and API (#67), the worker (#70), and the Jobs page and
MCP job tools. D9 is decided ([ADR 0001](adr/0001-jobs-engine.md)). GitHub issues as a job source, in part: the
platform can sign in as a GitHub App (#78), and open issues with a label become jobs, numbered within their
project, through the `mfactory-scheduler` service ([ADR 0002](adr/0002-issue-jobs.md)), which also comments on the issue
when the job needs a person or ends ([ADR 0003](adr/0003-issue-comments.md)) and takes the author's reply as the answer
([ADR 0004](adr/0004-issue-answers.md)).

The worker has run against a real model (2026-12-13, v0.27.1, `anthropic:claude-sonnet-5-5`): on a job on
the built-in pipe, `intake` answered `ACCEPT` and `reviewer` answered `CHANGES` with specific findings, one
model call each, in about 4 s. `spec` and `build` parked with "no agent" and were reported by hand. No change
was needed. Not yet seen live: a retry after a model error or an answer with no `OUTCOME` line.

1. GitHub issues as a job source, and per-project job numbers.
2. Executors for the steps that need a checkout: `build`, `checks`, `merge`, `verify` (B1, [ADR 0005](adr/0005-executors.md)). The sandbox service, workspaces and the `build` agent are built; durable runs, checks, merge and verify follow.
3. A1 contracts and rules, starting with tests of today's behaviour.
4. A3 shared state and handoff, now over the PostgreSQL job store: `take`, `release`, heartbeats.
5. A5 plugin, pointing at `/mcp`.
6. A2 python steps.
7. A6 evals beyond one agent: step and pipe level.
8. A7 Ask panel.

Keep Core free of git, `gh` and third-party dependencies beyond PyYAML and the database libraries.
