# Write and deploy an agent

Work in the home repository. Install `mfactory-cli` at the same version as the platform.

## Extend a default

```yaml
# agents/reviewer/agent.yaml
schema: 1
extends: reviewer
extra_prompt: extra.md
extra_tools: [lookup_ticket]
model: anthropic:claude-sonnet-5-5   # optional
```

With `extends`: `extra_prompt` is added after the default's prompt, `extra_tools` are added to its tools, `prompt` and `tools` replace them, and any other key replaces the default's value.

An extended agent runs the default's eval cases and its own. An own case with the name of one of the default's replaces it.

## A custom agent

```yaml
# agents/ticket-triage/agent.yaml
schema: 1
description: Sorts a new ticket.
model: anthropic:claude-opus-5-5
prompt: prompt.md
tools: [lookup_ticket]
outcomes: [ACCEPT, NEEDS-INFO, REJECT]
```

Without `extends`: `prompt` and `model` are required.

A tool is a typed Python function with a docstring in `tools.py`. Both the type hints and the docstring are what the model sees:

```python
def lookup_ticket(ticket_id: str) -> str:
    """The title and body of a ticket."""
    ...
```

When the spec declares `outcomes`, the agent ends its answer with `OUTCOME: <NAME>`.

## Eval cases

```yaml
# agents/ticket-triage/evals/cases.yaml
pass_rate: 0.9
cases:
  - name: rejects-missing-tests
    input: |
      Review this diff: ...
    expect:
      outcome: CHANGES
      contains: [tests]
      tools: [lookup_ticket]
      judge: Names the missing tests as the reason.
```

## Run and deploy

```bash
export ANTHROPIC_API_KEY=...
export MFACTORY_USERNAME=admin
export MFACTORY_PASSWORD=...          # when sign-in is on
mfactory-cli agents list
mfactory-cli eval ticket-triage
mfactory-cli agents deploy ticket-triage
```

`eval` posts each report, so the Evals page can show it. A platform that is not running is a warning, not a failure.

`agents deploy` runs the evals, then deploys if they pass. `--skip-evals` deploys without running them. A default agent cannot be deployed: it is always live.

Deploy uploads no files: the API has the home mounted, so it loads the draft itself.

::: warning A draft is not live
The worker runs a job step's agent from its latest snapshot. A draft in the home is never used.
:::

## Other systems

```yaml
extends: intake
extra_prompt: extra.md
connections:
  github: read
  jira_default: read
```

Give a connection's token as little access as you can. Anyone who can open an issue can try to steer the agent.

## An agent that runs elsewhere

```yaml
# agents/security-review/agent.yaml
description: The security team's review of a change.
a2a: ciso_agent
outcomes: [PASS, FAIL]
timeout_minutes: 60
```

The pipe step must set `reads`. The agent is sent what `reads` names. It gets no workspace.

## Next

- [Agents](/concepts/agents)
- [CLI](/reference/cli)
- [Policies](/concepts/policies)
