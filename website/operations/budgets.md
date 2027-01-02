# Budgets

A budget is the most dollars a project, or the whole organization, may spend on models in a calendar month (UTC). There is none until an admin of the organization sets one.

## Set a budget

Open **Settings**, **Budgets**, and press **Set** or **Change** on a row. Leave the amount empty for no cap. With 0, no agent starts.

Or ask the planner, as an admin: "cap shop at $50 a month", "how much is left?", "remove the budget of shop".

The page shows what was spent this month, and what the month will cost at the pace of the last 7 days. Users see the projects they see; the organization's row is for its admins.

## When a budget is reached

- An agent at work ends its step, so the spending can go a little over.
- No new step starts. The job shows as blocked, with the reason.
- Questions to an agent and to the planner are refused.
- After you raise the budget, or when the next month begins, jobs go on by themselves within 5 minutes.

To make a budget last longer, lower the [effort](/concepts/jobs#effort) of simple jobs.

The organization's budget covers every project and the planner. When it is reached the planner cannot run, so raise it on the page.

## Warnings

An admin sees a line on the home page when a budget is reached, or when it will be before the month ends. The planner says so too, in the chat.

## What is not counted

The costs are estimates from list prices, so your bill may differ. The page says how many runs have no known cost:

- a model with no price: add it to [`[prices]`](/reference/platform-toml#prices)
- a model server that does not say how many tokens it used
- agents that run elsewhere, over A2A or AgentCore. A budget does not stop them

Reading a reply on an issue, and evals run with `mfactory-cli`, are not counted at all. Set a limit at your model provider as well.

## Next

- [platform.toml](/reference/platform-toml)
- [Web UI](/guides/web-ui)
