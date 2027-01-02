# 0041: Policies are enforced in a new home

- Status: accepted, 2027-01-02
- Replaces one consequence of [0027](0027-policies.md): a new home no longer starts in log mode.

## Context

`mfactory-init` wrote `[policies] mode = "log"` into a new home's `platform.toml`, so that a first policy with a mistake
in it would not stop every agent. Someone who then wrote a `forbid` had to know to change a second file as well, and until
they did the policy refused nothing.

In a run with a real model, a comment on a ticket told the agent to close it, and the agent tried to. With the policy
enforced the call was refused. In log mode the ticket was closed, and the trace said that it would have been refused.

## Decision

1. A new home enforces its policies. The starter `platform.toml` no longer sets a mode, and the default was `enforce`
   already.
2. To try a policy first, write `mode: log` in its own file. The other policies keep holding.
3. `[policies] mode = "log"` stays, for someone who wants nothing refused at all.

## Consequences

- A new home runs as before until someone narrows it: its only policy, `base.yaml`, permits everything.
- A mistake in a policy is felt at once. An agent whose tools are refused goes on without them, and may answer worse or
  fail its step. The run's trace shows each refused call as failed, with the policy's name.
- `mode: log` in a file is only about what the file forbids. A call that no policy permits is refused all the same, so
  `base.yaml` should stay.
- Homes that exist are not changed. One that was made in log mode stays so until its `platform.toml` is edited.
