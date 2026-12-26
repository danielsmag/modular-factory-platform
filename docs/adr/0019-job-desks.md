# 0019: Job desks

- Status: accepted, 2026-12-26
- Extends [0014](0014-people-and-roles.md) and [0015](0015-people-on-trackers.md).

## Context

The home page was one board of every job a user may see. People want a board for a set of projects, shared with
users, teams or both, and someone who works on a desk has to be able to act on its jobs.

## Decision

1. A job desk has a name, projects, teams and users. It is kept in the platform database; its projects are named by id.
2. Being on a desk, by name or through a team, works as being in its projects' team: the user sees them and their
   jobs, starts jobs in them, and answers a maintainer's step, on the page, over MCP and with `/mfactory` on a tracker.
3. An organization admin manages every desk. A team admin manages the desks they made, within their reach: teams they
   administer, those teams' members, and projects of those teams or of no team. What a team admin only sees is not in
   their reach, so what one desk gave them cannot be passed on through another.
4. The page's board of every job is for organization admins. Others open the desks they are on.

Not changed: an author's step is the issue author's and an operator's the organization admin's. Only the project's team
is mentioned on a question, and only its admins start an outsider's issue.

## Consequences

- After upgrading, a user who is on no desk opens an empty home page until someone adds them to one. The Jobs page
  still lists what they may see.
- A desk keeps what it gives. It is checked against its maker's reach when it is saved, not when it is used: after a
  project moves to another team, or its maker stops being a team admin, the desk still opens it until an admin of the
  organization changes it.
- With sign-in off there are no users, and so no desks.
