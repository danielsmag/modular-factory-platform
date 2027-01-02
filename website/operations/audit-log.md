# Audit log

The audit log says who changed people, access and connections, and when. Open **Settings**, **Audit log**. Only an admin of the organization sees it.

## What is in it

| Action | On |
| --- | --- |
| `user.add`, `user.change`, `user.password` | a user: their name, admin role, whether they can sign in, and that the password changed |
| `account.change` | a user's GitHub, Jira or Slack account |
| `token.add`, `token.remove` | a user's API token, by its name, and the day a new one expires |
| `team.add`, `team.change`, `team.remove` | a team |
| `team.member.add`, `team.member.change`, `team.member.remove` | a team's member, as `team/username` |
| `desk.add`, `desk.change`, `desk.remove` | a job desk: its projects, teams and people |
| `connection.add`, `connection.change`, `connection.remove` | a connection: the names of the fields that changed |

Passwords, tokens and the values of connections are never in it.

**Through** is `mcp` for a change made with the MCP tools, and `page` for one made on the page or by a script that calls the API.

## What is not in it

- changes to a job: each job has its own log. Ask the planner, or read it with the [MCP tool](/reference/mcp) `job_log`
- changes from before the release that added the log
- budgets: [their page](/operations/budgets) says who set each one
- sign-ins
- a project's team and the policies: they are files of your home, so its git history has them
- connections set in environment variables, and changes made straight in the database

With sign-in off, the rows do not say who. Without the platform database there is no log.

## Keep a copy

Nothing on the platform changes or removes a row, but whoever can write to the database can. To keep a copy elsewhere, read the log with an admin's [API token](/guides/web-ui#settings):

```bash
curl -H "Authorization: Bearer $MFACTORY_TOKEN" http://127.0.0.1:4747/api/v1/audit
```

It gives the 500 newest changes. While `older` is true, ask again with `?before=` and the last `id`. The log is also part of a [backup](/operations/backup).

If the database goes away just after a change is made, the change stands and the line is in the API server's log: look for `not in the audit log`.

## Next

- [Web UI](/guides/web-ui)
- [Backup and restore](/operations/backup)
