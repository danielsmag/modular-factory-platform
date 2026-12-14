# 0005: The steps that need the code run on their own, in a sandbox apart from the secrets

- Status: accepted, 2026-12-14
- Decides: B1 and D7 in `docs/components-plan.md`, for `build`, `checks`, `merge` and `verify`. Builds on
  [0001](0001-jobs-engine.md) (the worker).

## Context

The worker runs a step's deployed agent with LangGraph, but only for agents that answer from text: `intake` and
`reviewer`. The steps that need the project's code have no executor, and a person reports `build`, `checks`, `merge` and
`verify` on the Jobs page. Running them means running a repository's code (its tests, its scripts) and an agent that
writes code, in the same platform that holds the database, the connections key, the GitHub token and the model keys.

## Decision

1. **`build` is a platform agent.** A default `build` agent, made and run with LangGraph like `intake`, which a home
   can extend (`extends: build`). It uses whatever model and API key the user chooses, on `mfactory-worker`, with the
   job's state in PostgreSQL. Claude Code, the Agent SDK and Managed Agents are not used.
2. **Checks run both:** the commands a project lists, run by the platform, and the repository's CI on the PR. Both
   must pass.
3. **The platform merges** the PR through GitHub's API when the pipe's `merge` step is on. A PR a person merged by
   hand moves the job on as `MERGED`, without a click on the page.
4. **A person can take over the job's branch** at any human step: check out `factory/<project>-<number>`, change it
   with their own tools (Claude Code, Cursor, an editor) and push. The scheduler sees a head that is not the job's
   `head_sha` and was not committed by the App, records "`github:<login>` pushed `<sha>`", takes the new head, and
   moves the job by `PUSHED`. By default that goes back to the checks, so a person's commits pass the same checks as
   the agent's before a merge pinned to them; a pipe can send `PUSHED` elsewhere. A push while `build` runs makes the
   agent's commit fail (`force: false`), and the step is `BLOCKED`: the person's commits are never overwritten.
5. **`verify`** is CI on the merge commit, plus the step's `url` when set. On a failure it comments or opens an issue.
   A revert PR waits for a later decision.
6. **Each is optional, and chosen in the pipe,** step by step: off (`enabled: false`), done by a person (`manual:
   true`), or run by the platform using only the keys the step sets. A key that is missing turns that part off.
7. **Untrusted code runs in a separate service, `mfactory-sandbox`,** never in the worker. The sandbox has no
   database, no connections key, no GitHub token and no model key: its one secret is `MFACTORY_SANDBOX_TOKEN`, which
   the worker sends. It is on a network the database is not on, with a read-only root, no capability but the five it
   needs (`SETUID`, `SETGID`, `CHOWN`, `DAC_OVERRIDE`, `KILL`), and limits on memory, CPU, processes and file size.
   The model loop stays in the worker; the worker sends each tool call to the sandbox.
8. **Each workspace has a Unix user of its own** (a number from a private range, with no entry in `/etc/passwd`),
   who owns its files (mode 700) and runs its commands, with an empty environment and `HOME` inside the workspace.
   A command cannot read another workspace's files nor the sandbox's. This separates jobs from each other and from
   the service. It is not a VM boundary: a kernel exploit crosses it. A container or microVM per job is Hub C7.
9. **No git in the platform.** The worker reads a commit through GitHub's API (a tarball) and commits through it
   (the Git Data API: blobs, a tree on the base tree, a commit, a ref moved with `force: false`). A repository's hooks
   and `.git/config` can never run in the worker, and a GitHub App's API commits are signed by GitHub.
10. **What changed is measured against what the sandbox was given,** not against GitHub's tree. The tarball is made
    by `git archive`, which leaves out `export-ignore` files and rewrites `export-subst` ones; measured against the
    tree, those would look like the agent deleted and edited them. The sandbox keeps the file list it unpacked, with
    each file's git blob id, and `changes()` is the difference from it. What a `.gitignore` names (`node_modules/`) is
    not part of a change.
11. **State lives in PostgreSQL.** A step that waits (CI running, a merge settling) is released with a note and a time
    to look again, as the worker already does. It is never held in a process.

## Consequences

- A second image, `ghcr.io/danielsmag/mfactory-sandbox`, pushed by the release workflow, with Python, Node, git and a
  C toolchain. A project that needs more (Go, Java) builds `FROM` it and sets `MFACTORY_SANDBOX_IMAGE`.
- The compose file has two networks. Only the worker is on both.
- The sandbox's network is open, since installing packages needs it. A command can reach the internet; it holds no
  secret, and the GitHub token never enters it. A deny-by-default egress proxy is later work.
- Git LFS files and submodules are not in a tarball. A repository that has them is built without them.
- The job's `head_sha` is the commit the platform last checked, not the PR's head. A merge pinned to it fails when a
  person pushed after the checks, until the scheduler has seen the push and the checks have run again.
- `MFACTORY_SANDBOX_TOKEN` is written to `.env` by `mfactory-init` when it is missing; the services read it at their
  next start.

## Alternatives

- **Run the repository's code in the worker.** Simplest, and the model keys, the database URL and the GitHub token
  would be in the environment of code anyone can put in a pull request.
- **A container per job.** Stronger, and needs the platform to hold the Docker socket (a root-equivalent secret) or
  an orchestrator. Left for the Hub (C7).
- **Clone with git in the worker.** A clone runs the repository's configuration and hooks on the platform's machine,
  and its commits would be signed by nobody.
- **Trust a person's push and merge it as it is.** Faster, and a merge would carry code no check has seen. A pipe
  that wants it says `on: { PUSHED: ready-to-merge }`.
- **Lock the branch while the job runs.** Keeps the platform's view simple, and takes away the way a person finishes
  what the agent started.
- **Claude Code, the Agent SDK or Managed Agents as the build agent.** Tied to one model vendor, where users choose
  their own model and key.
