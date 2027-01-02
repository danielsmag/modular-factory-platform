# Web UI

The page and the API share one port, `http://127.0.0.1:4747` by default.

Sign in with the user `admin` and `MFACTORY_ADMIN_PASSWORD` from `.env`. `[auth] login = false` turns sign-in off.

## Work

| Page | What it is |
| --- | --- |
| Job desk | Jobs that need a person. Organization admins see every job they may see; others open the desks they are on |
| Jobs | The list, New job, and one job: steps, files, history, live trace |
| Trackers | GitHub issues and Jira tickets |

On a job you can answer a human step, assign it, make it wait, continue, and stop it. A stopped job ends as rejected, with your reason in its history and on its issue, and cannot be started again. A coding tool may not answer a step that waits for a person.

## Planner panel

**Planner** in the top bar opens a chat beside any page. Ask it about your projects, jobs, runs and costs, such as "what happened to MF-55". It knows which page you have open, so "why does this job wait?" works on a job's page.

- It sees only what you may see.
- Ask it to change a job and it does so at once, as you: start, assign, pause, continue or stop a job, open a sub job, or answer a step. It can do what you can do on the page, and no more. An approval it gives for you counts as yours.
- One message makes at most 5 changes. The panel lists them, and the job's history and log say they came through the planner.
- While it works, the panel shows what it looks up. A job's key in an answer links to the job.
- Your conversations are yours alone. With sign-in off, everyone shares them.
- Each answer spends model tokens, shown under it. It needs a running worker and a model key, as the other agents do.

To change its prompt or model, make `agents/planner/` in the home with `extends: planner`, and deploy it. Tools and connections added there are not used.

To let the planner only read, add a [policy](/concepts/policies):

```yaml
# policies/planner.yaml
description: The planner only reads.
agents: [planner]
forbid:
  - tools: ["*"]
    writing: true
```

A new home starts with `[policies] mode = "log"`, which refuses nothing. Set it to `enforce` first.

## Setup

| Page | What it is |
| --- | --- |
| Projects | Followed repositories, pipes, problems |
| Pipelines | A project's pipes and files |
| Agents | Defaults and drafts, status, prompt, tools |
| Evals | Eval runs posted by the CLI |
| Policies | The home's policies and what looks wrong |
| Planner | Findings from the followed repositories |

## Settings

| Page | Who |
| --- | --- |
| Connections | Everyone reads; the organization admin changes them |
| Users | Organization admin |
| Teams | Signed-in users |
| Job desks | Signed-in users; admins manage |
| Account | Profile, password, API tokens |

A token starts with `mfp_`, is shown once, and is what scripts and MCP clients send as `Authorization: Bearer`. A token cannot make or remove tokens.

## Docs

The **Docs** button in the top bar opens this site.

## Next

- [People, teams, desks](/guides/people-teams-desks)
- [API](/reference/api)
