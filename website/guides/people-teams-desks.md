# People, teams, desks

With `[auth] login` on (the default), the platform keeps one organization, its teams and its users.

## Sign in

A person signs in with a username and a password. The first user is `admin`, an admin of the organization. `mfactory-init` writes `MFACTORY_ADMIN_PASSWORD` to `.env` when it is not set. Changing that variable later changes nothing.

Five wrong passwords in 15 minutes hold a username off.

With sign-in off, anyone who reaches the API may do everything.

## Roles

| Role | May |
| --- | --- |
| Organization admin | Make users and teams, disable a user, reset a password, change connections, manage every desk |
| Team admin | Add and remove the team's members; manage desks they made, within their reach |
| User | Own name, password, tracker accounts, and the projects they can see |

A tracker account (GitHub username, Jira account id) belongs to one user. The user types it. An organization admin can correct it.

## Who sees a project

A user sees a project, its jobs and its Board when they are in the project's team, when the project names none, when they are on a desk that includes it, or when they are the organization's admin.

A project names its team with `team: <id>` in `projects/`. A project whose team does not exist is the admin's alone.

## Who answers a step

On the page, a maintainer's step is answered by the project's team, an author's step by the user whose GitHub or Jira account opened the issue, and an operator's by the organization's admin, who may answer any.

## Job desks

A job desk has a name, projects, teams and users. Being on a desk works as being in its projects' team: the user sees them, starts jobs, and answers a maintainer's step.

A desk also shows the jobs of other projects that are assigned to one of its teams, or wait for one, such as a sub job another team opened. Only members of that team, and organization admins, see those.

After upgrading, a user who is on no desk opens an empty home page until someone adds them to one. The Jobs page still lists what they may see.

With sign-in off there are no users, and so no desks.

## API tokens

Make a token on the Account page. Scripts send `Authorization: Bearer mfp_...`. A write also needs `X-Requested-By: mfactory`.

Choose how long it works: 7, 30, 90 or 365 days. After that, requests with it get 401, and the list shows it as **Expired** until you remove it. A token cannot be renewed, so make a new one and put it in place of the old one. Nothing reminds you before the date.

Tokens made before tokens had an expiry date keep working, and the list shows **Never**. Remove the ones you no longer use.

## Next

- [Web UI](/guides/web-ui)
- [Projects](/concepts/projects)
