# 0017: Scripts and MCP clients sign in with API tokens

- Status: accepted, 2026-12-25
- Decides: how something without a browser says who it is. Extends [0014](0014-people-and-roles.md).

## Context

The page has a session cookie. `/mcp` had no sign-in, and scripts had none they could use.

## Decision

1. A user makes and removes their own tokens on the Account page. A token starts with `mfp_`, is shown once, and is
   kept as its SHA-256 hash.
2. The API takes `Authorization: Bearer <token>` in place of the cookie. A token does what its user may do, except
   make or remove tokens.
3. With `[auth] login` on, `/mcp` takes only a token, never a cookie, and its tools answer with what the user sees.
4. `report_outcome` records the token's user as `mcp:<username>`, so a tool's answer never counts as that person's
   approval or rejection. Its `by` argument is gone.

## Consequences

- An MCP client set up before this stops working until it is given a token.
- A token has no expiry. A new password does not end it; disabling the user stops it.
