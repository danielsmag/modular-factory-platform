# 0027. Policies permit and forbid tool calls, in the home

Status: accepted, 2026-12-28.

## Context

Each agent said for itself, in `agent.yaml`, what it may use. Nothing let whoever runs the platform say "no agent may
do this", or "not on this team's jobs". A project's hooks can refuse a call, but they are written in the project's
repository and only see the workspace tools.

## Decision

- The home's `policies/` folder holds one YAML file per policy, with `permit` and `forbid` lists of tool names and `*`
  patterns. The model is that of Amazon Bedrock AgentCore's policies: a call goes through when a policy that applies
  permits it and none forbids it.
- A policy says what it is attached to (`agents`, `teams`, `pipes`, `projects`). Agents, pipes and teams do not choose
  their policy. A job's teams are the one it is assigned to and the one that owns its project.
- The runner asks before every tool call, the agent's own `tools.py` functions included.
- `mode: log` on a file, or `[policies] mode = "log"` in `platform.toml`, refuses nothing and notes what it would have.
- A policy file that cannot be read parks the step.
- No Cedar and no conditions on a call's arguments. The engine is behind `PolicyEngine`, so one can take its place.

## Consequences

- A home without `policies/` works as before. `mfactory-init` writes `policies/base.yaml`, which permits everything,
  when the home has no `policies/` folder, and leaves an existing folder alone.
- A new home starts in log mode. A home made earlier has no `[policies]` section and so enforces; with only
  `base.yaml` that refuses nothing.
- `run` is one tool: a policy can forbid it, not choose its commands.
- `mfactory-cli eval` has no job, and runs without policies.
