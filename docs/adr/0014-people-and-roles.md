# 0014: the platform has its own users

## Decided

- The platform keeps one organization, its teams and its users in PostgreSQL. Every row that will differ between
  organizations points at the organization, so a second one can be added without rewriting tables.
- A person signs in with a username and a password (scrypt). The session is a random token in an `HttpOnly`,
  `SameSite=Strict` cookie; the database keeps its SHA-256. Five wrong passwords in 15 minutes hold a username off.
- `mfactory-init` makes the first user, `admin`, an admin of the organization, with `MFACTORY_ADMIN_PASSWORD`, which
  it writes to `.env` when it is not set.
- `[auth] login` (on by default) turns sign-in on. With it off, or with no database, anyone who reaches the API may
  do everything, as before.
- The roles are organization admin, team admin and user. An organization admin makes users and teams, disables a
  user and resets a password; a team admin adds and removes its members; every user keeps their own name, password
  and tracker accounts. There is no role for managing people alone.
- A tracker account (GitHub username, Jira account id, Slack member id) belongs to one user. The user types it and
  nothing proves it is theirs: an organization admin can correct it.
- A project names its team with `team: <id>`. A user sees a project, its jobs and its Board when they are in the
  team, when the project names none, or when they are the organization's admin. A project whose team does not exist
  is the admin's alone, and the Projects page says so.
- On the page, a maintainer's step is answered by the project's team, an author's step by the user whose GitHub or
  Jira account opened the issue, and an operator's by the organization's admin, who may answer any. The job records
  who it was.
- Connections and agent deployments belong to the organization: everyone reads them, its admin changes them.
- `mfactory_core.users.Access` holds the rules, for the page and later for the trackers.

## Why

Who may answer a job, see it or start one was borrowed from GitHub and Jira, and the page asked nobody. A username
and a password need no outside setup; signing in with GitHub or an identity provider can be added later.

## What it costs

- A release with this asks for a password where there was none. `mfactory-cli` needs `MFACTORY_USERNAME` and
  `MFACTORY_PASSWORD`.
- `/mcp` does not ask for a user yet: it still answers any client on this machine. API tokens will close that.
- The cookie is not `Secure`, as the platform is reached over http on this machine.
