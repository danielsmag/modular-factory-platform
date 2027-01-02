# 0047: Changes to people, access and connections are logged

- Status: accepted, 2027-01-02
- Extends [0014](0014-people-and-roles.md) and [0035](0035-people-stop-jobs.md).

## Context

Every change a person makes to a job is logged, and a budget keeps every value it had. Nothing said who made a user an
admin, put someone on a team or a job desk, or changed a connection. A removed team or connection left no trace.

## Decision

1. `mfactory_audit` keeps a row for each change to a user, a password, a linked account, an API token, a team, its
   members, a job desk and a connection: who, when, through what, on what, and what it was and is now. It names people
   and things as text, so a row outlives them.
2. `People`, `Desks` and the connections' routes write it. A new way to change one of these goes through them, or it is
   not logged. A save that changes nothing adds no row.
3. No secret is in it. A password's row says only that it changed. A connection's names the fields that changed, and
   gives no value, secret or not.
4. An admin of the organization reads it, in Settings or at `GET /api/v1/audit`. With sign-in off anyone does, and the
   rows name nobody.
5. Nothing on the platform changes or removes a row.

## Consequences

- A row is written after its change, in a transaction of its own, as connections may be kept outside the database. If
  the database goes away between the two, the change stands and only the process's log has the line.
- Sign-ins, right or wrong, are not in it. They would add much more, with addresses and a time after which to remove
  them.
- What is changed in files is not in it: a project's team and the policies are in the home, and git has their history.
  Nor are connections set in the environment, a change made straight in the database, or the first `admin`, whom
  `mfactory-init` makes.
- `page` says that a change came through the API. A script with a token looks the same as the page.
- The log only grows, and who can write to the database can change it. Copy it elsewhere if that matters to you.
- Without the platform database nothing is logged, also when connections are kept in AWS.
