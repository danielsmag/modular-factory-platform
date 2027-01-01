---
name: mfactory-write-agent
description: Write, change, evaluate and deploy an mfactory agent - the agent.yaml, prompt.md, tools.py and evals/cases.yaml in agents/<name>/ of an mfactory home repository (the folder with platform.toml). Use when the user wants a new agent for a pipe's step, or to change a default one such as the reviewer.
---

# Write an agent

Work in the home repository: the folder with `platform.toml`. An agent is the folder `agents/<name>/`, and the folder's
name is the agent's name. A folder that starts with `_` is skipped: `agents/_example/` shows every key with a comment, so
read it first.

## 1. Decide what it is

- **Which step runs it?** A pipe's `agent` step runs the agent named after the step. A `review` step runs `reviewer`. So
  the name comes from the pipe, and a new agent does nothing until a pipe has a step of its name: see the
  `mfactory-write-pipe` skill.
- **Is there a default to build on?** `mfactory-cli agents list` shows them, and `mfactory-cli agents show <name>` the whole
  prompt. Prefer extending one: its prompt, tools and eval cases stay.
- **Which outcomes?** They must be the words the step has under `on`. An answer with another word is a failed run.

## 2. Write it

Changing a default:

```yaml
# agents/reviewer/agent.yaml
schema: 1
extends: reviewer
extra_prompt: extra.md      # added after the default's prompt. `prompt` would replace it
```

A new agent:

```yaml
# agents/ticket-triage/agent.yaml
schema: 1
description: Sorts a new ticket.
model: anthropic:claude-sonnet-5-5
prompt: prompt.md
tools: [lookup_ticket]
outcomes: [ACCEPT, NEEDS-INFO, REJECT]
```

```python
# agents/ticket-triage/tools.py
def lookup_ticket(ticket_id: str) -> str:
    """The title and body of a ticket, given its id."""
    raise NotImplementedError("call your tracker here")
```

- **The prompt** says what the agent is given, how to decide between the outcomes, and what to write. Do not explain the
  `OUTCOME:` line: the platform adds that.
- **A tool** is a typed function with a docstring. The model reads both. It reads a secret with
  `Connection.get("<id>").value("token")` from `mfactory.sdk`, never from the file.
- **Give only what it needs.** `workspace` is `none` unless it must read (`read`) or change (`write`) the project's files.
  `connections` with `read` gives a system's read-only tools; a list names tools that may write.
- **No key** in any file. The model's key comes from a connection or the environment.

## 3. Write the cases

At least one per outcome, and one for the mistake you most fear:

```yaml
# agents/ticket-triage/evals/cases.yaml
pass_rate: 0.9
cases:
  - name: accepts-a-clear-ticket
    input: Ticket T-1042. Printing the invoice fails on page 2 with error E17 since yesterday.
    expect:
      outcome: ACCEPT
      tools: [lookup_ticket]
  - name: asks-what-is-missing
    input: Ticket T-1043. It does not work.
    expect:
      outcome: NEEDS-INFO
      judge: Asks the author what they did or what they saw.
  - name: rejects-spam
    input: Ticket T-1044. Buy cheap watches now!!!
    expect:
      outcome: REJECT
```

Use `judge`, a second model call, only for what `outcome`, `contains` and `tools` cannot say.

## 4. Check, evaluate, deploy

```bash
mfactory-cli agents show <name>      # free: says what is wrong, or shows the merged agent
mfactory-cli eval <name>             # calls the model. Needs its key in the shell, such as ANTHROPIC_API_KEY
mfactory-cli agents deploy <name>    # evaluates again if needed, then makes it live
```

- `show` is free: run it until it is clean. `eval` costs tokens: say so before the first run.
- **Deploy only when the user says so.** Until then jobs use the last deployed version; after it, every job's next run of
  that step uses the new one. Never pass `--skip-evals` unless they ask.
- When a case fails, read the answer before changing anything. Fix the prompt for a real mistake, and the case only when
  the case is wrong. Do not lower `pass_rate` to get through.
