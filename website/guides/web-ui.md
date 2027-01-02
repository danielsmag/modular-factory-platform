# Web UI

The page and the API share one port, `http://127.0.0.1:4747` by default.

Sign in with the user `admin` and `MFACTORY_ADMIN_PASSWORD` from `.env`. `[auth] login = false` turns sign-in off.

## Work

| Page | What it is |
| --- | --- |
| Job desk | Jobs that need a person. Organization admins see every job they may see; others open the desks they are on |
| Jobs | The list, New job, and one job: steps, files, history, live trace |
| Trackers | GitHub issues and Jira tickets |

On a job you can answer a human step, assign it, set its priority and its [effort](/concepts/jobs#effort), make it wait, continue, and stop it. A stopped job ends as rejected, with your reason in its history and on its issue, and cannot be started again. A coding tool may not answer a step that waits for a person.

## Alerts

The top of the job desk, which is the home page, lists what needs you, one line each, whichever desk is open:

- **Waits for you**, or for a team of yours: someone paused the job until you have done something.
- **Needs an answer**: the job is at a step you may answer, such as an approval.
- **Stuck**: the job goes on only when somebody sees to the cause, such as a missing model key, or a job it waited for that failed.
- **Budget reached** and **Budget runs out**: a [monthly budget](/operations/budgets) that is used up, or will be this month at the pace of the last 7 days. Only admins of the organization get these.
- **Duplicate** and **Dependency**: what [the planner found](#what-the-planner-finds).
- **Scheduled**: an answer to one of your [scheduled questions](#scheduled-questions) that you have not read.
- **Project**: a project whose pipes cannot be read.

A job assigned to someone else is theirs, and not in your list. Urgent and high jobs come first. A line goes away when the thing is done. With nothing to do there is no list.

The **✕** on a line dismisses it. That only hides it, for you and in this browser: the job, the budget or the finding stays as it is. The line comes back when what it says changes, for example when a budget that was running out is reached. **Bring back** shows the dismissed ones again. An answer to a scheduled question has **Mark as read** instead.

## Planner panel

**Planner** in the top bar opens a chat beside any page. Ask it about your projects, jobs, runs and costs, such as "what happened to MF-55". It knows which page you have open, so "why does this job wait?" works on a job's page.

- It sees only what you may see.
- Ask it to change a job and it does so at once, as you: start, assign, pause, continue or stop a job, change its priority or effort, open a sub job, or answer a step. It can do what you can do on the page, and no more. An approval it gives for you counts as yours.
- An admin of the organization can have it set a [budget](/operations/budgets). It also tells them when one runs out.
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

If `platform.toml` has `[policies] mode = "log"`, as homes made by release 0.49.0 or earlier may, this refuses nothing. Set it to `enforce` first.

## What the planner finds

The planner also compares the open jobs by itself, and looks for two that ask for the same work, or one that needs what another makes. The alerts on the home page ask about each:

- **Hold** makes the job wait until the other one is done.
- **Stop** ends a duplicate as rejected, for good.
- **Not a duplicate**, or **No, it does not**, turns the finding down for everyone. That pair is not reported again.
- **Ask the planner** opens the chat with a question about it.

It changes nothing by itself: a decision is yours, needs the same rights as on the job's page, and is logged. You see a finding only when you see both of its jobs. The **Planner** page lists them all, also those already decided, and says when the last scan ran or why it failed.

A scan starts at most every 30 minutes, and only when a job is new or has moved. It spends model tokens: change `scan_minutes` in [platform.toml](/reference/platform-toml#planner), or set it to 0 for no scans.

## Scheduled questions

The planner can answer a question of yours each hour, day or week, such as "which of my jobs failed since yesterday, and why?". Write it in the chat, in your own words:

- "Every morning at 9, tell me which of my jobs failed."
- "Ask that on Mondays instead."
- "Pause the one about costs."
- "What do you have scheduled for me?"

The planner says back what it scheduled, and when. Good to know:

- The answer is an alert on your home page until you have read it. The last one stays on the **Planner** page.
- The planner only reads for it, and sees what you see at that time. It can propose a change, and you ask for it in the chat.
- Your scheduled questions are yours alone. The time is in the time zone of your browser.
- The **Planner** page lists them, and can pause or delete one.

Each answer spends model tokens. You can have 20: change `max_tasks` in [platform.toml](/reference/platform-toml#planner), or set it to 0 for none.

## Setup

| Page | What it is |
| --- | --- |
| Projects | Followed repositories, pipes, problems |
| Pipelines | A project's pipes and files |
| Agents | Defaults and drafts, status, prompt, tools |
| Evals | Eval runs posted by the CLI |
| Policies | The home's policies and what looks wrong |
| Planner | Your scheduled questions, and what the planner found in the open jobs |

## Settings

| Page | Who |
| --- | --- |
| Connections | Everyone reads; the organization admin changes them |
| Users | Organization admin |
| Teams | Signed-in users |
| Job desks | Signed-in users; admins manage |
| [Budgets](/operations/budgets) | Everyone sees their projects; the organization admin changes them |
| [Audit log](/operations/audit-log) | Organization admin |
| Account | Profile, password, API tokens |

A token starts with `mfp_`, is shown once, and is what scripts and MCP clients send as `Authorization: Bearer`. A token cannot make or remove tokens.

## Docs

The **Docs** button in the top bar opens this site.

## Next

- [People, teams, desks](/guides/people-teams-desks)
- [API](/reference/api)
