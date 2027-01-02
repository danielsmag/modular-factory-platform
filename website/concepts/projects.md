# Projects

A project is a GitHub repository the home follows. Subscriptions live in `projects/`: every `*.yaml`, `*.yml` and `*.py` file. A name starting with `_` or `.` is skipped, so helpers can sit next to them.

A broken file is reported. The others still load.

## YAML

```yaml
# projects/shop.yaml
projects:
  shop:
    repo: acme/shop
    description: The shop.
    tags: [backend]
    team: shop                 # platform team id; without it, everyone sees the project
    teams: [acme/shop]         # GitHub teams, as org/team-slug
    owners: [noa]
    branch: main               # default: the repository's default branch
    issues: { label: factory } # or false, to take no issues
    connections:
      github: github_acme      # in place of github_default
```

`repo` is required, as `owner/name`. The owner is the project's org.

## Python

```python
# projects/frontend.py
from mfactory.sdk import Project

for name in ("web", "admin"):
    Project(f"acme/{name}", tags=["frontend"], teams=["acme/web"], owners=["noa"])
```

Python files run in their own process, with no environment (so never a token), a time limit, and a cache by content.

## What the platform reads

The platform reads each repository's `factory/` folder: `factory/factory.toml` and `factory/pipes/`. It keeps that folder in the home's `.cache/repos/`, and asks GitHub for the branch tip at most once per `[refresh] seconds`.

Without a GitHub token only public repositories can be read, at 60 requests an hour. See [Connections](/concepts/connections).

Jira needs nothing in `projects/`. A labelled ticket of any Jira project finds its project. See [GitHub and Jira](/guides/github-and-jira).

## Who sees a project

With sign-in on, a user sees a project when they are in its team, when the project names none, when they are on a job desk that includes it, or when they are the organization's admin.

## Next

- [Pipes](/concepts/pipes)
- [People, teams, desks](/guides/people-teams-desks)
