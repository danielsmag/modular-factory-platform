# 0048: API tokens expire

- Status: accepted, 2027-01-02
- Builds on [0017](0017-api-tokens.md), whose tokens had no expiry, and [0047](0047-audit-log.md).

## Context

A token worked until its user removed it or was disabled. One that leaked, or was left on an old laptop, stayed open
for ever. Nobody but its user sees it in a list, so an admin could not find it either.

## Decision

1. Every new token has an end: 1 to 365 days after it is made, and 90 when nothing is said. There is no token without
   an end, and no setting for it.
2. A token that has run out is refused like a wrong one, with 401, by the API and by `/mcp`. It stays in its user's
   list as expired until they remove it, so that they can see why a script stopped.
3. A token is not renewed. Its user makes a new one.
4. Tokens made before this keep working, without an end.
5. The audit log's row for a new token says on what day it ends.

## Consequences

- A script or an MCP client needs a new token at least once a year, and somebody has to remember it: nothing warns
  before the end.
- An upgrade stops no script. The tokens from before stay open until their users remove them, and the admin cannot see
  who has one.
- The 401 does not say that the token has run out. The list on the page does.
- A new password still does not end tokens.
