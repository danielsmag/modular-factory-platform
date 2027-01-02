---
name: mfactory-setup-home
description: Set up or change an mfactory home repository - platform.toml, the projects it follows, connections, and policies on what agents may do. Use when the user installs the platform, adds a repository for it to follow, connects GitHub, Jira or a model, turns on issues, or wants to limit agents.
---

# Set up a home

The home is the folder with `platform.toml`: the platform's settings, kept in git. If there is none yet, read
[references/install.md](references/install.md).

**Secrets never go in the home's files or in this chat.** They go in `.env`, which git ignores and the user edits, or in
Settings, Connections on the page. Check that `.gitignore` has `.env` before any commit, and do not print `.env`.

## Follow a repository

Any `*.yaml` in `projects/` that does not start with `_`:

```yaml
# projects/acme.yaml
projects:
  web:
    repo: acme/web
    description: The shop.
    tags: [frontend]
    team: web                 # a team's id on the platform. Without it everyone sees the project
  legacy:
    repo: acme/legacy
    branch: develop           # where its pipes are read from. Default: the repository's default branch
    issues: false             # its issues never become jobs
    connections: { github: github_acme }      # in place of github_default
```

Remove the `hello-world` example when the first real project is there. `list_projects` then shows each project with its
problems, such as a repository the token cannot read.

## Connect systems

The user makes these on the page, under Settings, Connections, each with a Test button. `list_connections` shows which
exist, never their values.

| Connection | For |
| --- | --- |
| `github_default` | Reading private repositories, commits and pull requests by agents, and issues. A GitHub App or a token |
| `anthropic_default`, `openai_default` | The models' keys |
| `jira_default` | Jira tickets that become jobs |

Give a token the least it needs: contents and pull requests to write for the `build` agent, issues to write for comments.

## Settings

`platform.toml` lists every setting in a comment, with its default. Uncomment only what changes. A variable
`MFACTORY__<SECTION>__<KEY>` wins over the file. After a change: `docker compose restart`.

**Before issues become jobs**, tell the user what that means: an open issue with the label (`[issues] label`, by default
`factory`) starts agents that spend tokens, whoever wrote it. On a public repository set `authors` under `[issues]` to
`"users"` or `"team"`.

## Limit the agents

One file in `policies/` is one policy. A call goes through when a policy permits it and none forbids it, so keep `base.yaml`,
which permits everything, and narrow it with others:

```yaml
# policies/legal.yaml
schema: 1
description: The legal team's jobs change no file and write to no other system.
teams: [legal]                # or agents, pipes, projects
forbid:
  - tools: [write_file, edit_file, delete_file]
  - tools: ["*__*"]           # every tool of every connection
    writing: true             # that is not marked as read-only
```

A policy holds from the next run. To try one first, put `mode: log` in its file: it refuses nothing, and each run's trace
says what it would have. Look at a few runs, and take the line out when the user agrees. A home made before this was the
default may have `mode = "log"` under `[policies]` in `platform.toml`: **there no policy protects anything**, so say that.

A repository's own pipe chooses its pipe names, so attach what must hold by `teams`, `projects` or `agents`, not by `pipes`.
`list_policies` says what looks wrong, such as a misspelled tool.

## Next

- An agent of their own: the `mfactory-write-agent` skill.
- The steps a job goes through: the `mfactory-write-pipe` skill, in the project's repository.
