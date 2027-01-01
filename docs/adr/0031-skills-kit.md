# 0031: The CLI installs skills that teach a coding tool the platform

- Status: accepted, 2026-12-30

## Context

The MCP server gives a coding tool the platform's facts and actions, but not how to do a whole task with them: when to
start a job, what to do at a step that waits for a person, how to find why a run failed. That was only in this
repository's READMEs, where a user's coding tool does not look.

## Decision

1. The platform ships skills: folders with a `SKILL.md`, which Claude Code, Codex and Cursor read. Their names start with
   `mfactory-`.
2. `mfactory-cli skills install` asks which tool the user has (Claude Code, Cursor, Codex) and where to install: their own
   folder, for every repository, or the home repository, to be committed for the team. `--tool` and `--user` or `--home`
   answer for a script. The CLI is installed at the platform's version, so the skills match it. The SDK is not used: a
   coding tool does not look in Python's packages.
3. The files are in `mfactory-core`, which both the CLI's wheel and the image carry.
   `mfactory-init` writes them into a new home, for every tool, and never again: a skill the user deleted stays deleted.
4. A manifest next to the skills keeps their release and a hash per file. `skills update` leaves a file the user changed,
   names it, and exits 1. `--force` replaces it.
5. A skill holds no facts of an installation: it says which tool to ask. It is advice, and no limit rests on it. The server
   keeps refusing what a coding tool may not do.

## Consequences

- The copies grow old until someone runs `skills update`. `agents list` warns when they are from another release.
- A change to an MCP tool may need a change to a skill.
- The commands store no token. `install` prints how to add the MCP server.
