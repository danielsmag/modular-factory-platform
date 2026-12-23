# 0015: Teams decide who may answer on GitHub and Jira

- Status: accepted, 2026-12-23
- Decides: who a `/mfactory` reply is taken from. Extends [0014](0014-people-and-roles.md) to the trackers, and
  replaces point 2 of [0008](0008-free-text-replies.md) when sign-in is on.

## Context

Who could answer a maintainer's step was borrowed from the tracker: push rights on GitHub, and on Jira anyone who
could comment. The platform now knows its users and teams, and the page already asks them.

## Decision

1. With `[auth] login` on, the reply's account is looked up among the accounts users linked. Its user answers if they
   are in the project's team, if the project names none, or if they are the organization's admin. The tracker's own
   rights are not asked.
2. A refused reply is answered once, saying who may answer and how to link an account. The question says it too.
3. The job records `github:<login>` or `jira:<id>`, and shows the user's name.
4. A step for the author is answered by the issue's author, as before, linked or not.
5. With sign-in off nothing changes.

## Consequences

- Turning sign-in on, or upgrading to this, stops replies from people who have not linked their account. Link
  accounts and name teams first.
- An account is what a user typed: nothing proves it is theirs. One account belongs to one user, and an
  organization admin can correct it.
