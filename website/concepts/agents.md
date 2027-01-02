# Agents

Pipes name agents in their steps. An agent is defined, extended and tested in the home, then deployed.

| State | Where it lives | Who uses it |
| --- | --- | --- |
| Default | shipped with the app | always; it changes only with a release |
| Draft | `<home>/agents/<name>/` | the developer and `mfactory-cli eval` |
| Deployed | a numbered snapshot in PostgreSQL | the running system |

Default agents are never copied into the home. Editing a file changes only the draft. Jobs keep using the last deployed snapshot until you deploy again.

The default agents are `intake`, `spec`, `build`, `reviewer` and `approve`, whose outcomes match the default pipe; `pick-teams`, for a `jobs` step with `choose`; `read-reply`; and `planner`, which answers people in the [Planner panel](/guides/web-ui#planner-panel) and is no step of a pipe.

## Folder

The folder name is the agent's name: lowercase letters, digits and hyphens. A folder whose name starts with `_` or `.` is skipped.

```
agents/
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

## Model key

The key is never in `agent.yaml`. Lookup order: the connection named by `key:`, else `<provider>_default` (`anthropic_default`, `openai_default`), else `ANTHROPIC_API_KEY` or `OPENAI_API_KEY`.

`mfactory-cli eval` reads the environment only. It does not read the home's `.env`.

## Workspace

An agent answers from the text it is given, unless `agent.yaml` says it may look at the project:

```yaml
workspace: write           # none (the default), read or write
```

With `read` or `write`, the worker opens a copy of the job's repository in the sandbox. The default `build` agent has `workspace: write`. The agent never commits: the worker commits what a `write` agent changed and opens a pull request.

## Next

- [Write and deploy an agent](/guides/write-and-deploy-an-agent)
- [Policies](/concepts/policies)
- [CLI](/reference/cli)
