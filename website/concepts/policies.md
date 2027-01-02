# Policies

The home's `policies/` folder says which tools an agent may call. One file is one policy, named after the file.

```yaml
# policies/legal.yaml
schema: 1
description: The legal team's jobs change no file and write to no other system.
teams: [legal]                   # also: agents, except, pipes, projects
forbid:
  - tools: [write_file, edit_file, delete_file]
  - tools: ["*__*"]              # every tool of every connection
    writing: true                # that its server does not mark as read-only
```

A call goes through when a policy that applies to the run permits it and none forbids it. `base.yaml`, which the home starts with, permits everything.

A policy that names two attachments applies when both match. One that names none is for every run. A job's teams are the team it is assigned to and the team that owns its project.

A tool is named as the model sees it: a workspace tool (`read_file`, `run`), a function of `tools.py`, or `<connection id>__<tool>`. The `planner`'s tools are the platform's own, such as `stop_job`; its page under **Agents** lists them.

A refused call is answered with the policy's name and description, and the run goes on. The run's trace shows the call as failed.

## Log mode

A policy holds from the next run. To try one first, put `mode: log` in its file: it refuses nothing, and the run's trace notes what it would have refused. Take the line out when the trace looks right.

`[policies] mode = "log"` in `platform.toml` does the same for every policy.

::: warning Check an older home
A home made by release 0.49.0 or earlier may have `mode = "log"` in its `platform.toml`. Nothing is refused there until you change it to `enforce`.
:::

## Where to look

The **Policies** page (under Agents) lists them and what looks wrong, such as a misspelled tool. An agent's page shows each of its tools as allowed or refused. A file that cannot be read is also on the dashboard's banner.

The folder is read when a run starts. A file that cannot be read parks the step.

::: tip Attach by team or project
A pipe's name is chosen in the project's repository, so attach what must hold by `teams`, `projects` or `agents`.
:::
