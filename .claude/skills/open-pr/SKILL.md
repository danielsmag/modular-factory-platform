---
name: open-pr
description: >-
  Open a new branch and a pull request into master for modular-factory-platform.
  Use when the user asks to start a branch, open a PR, or ship a change
  to master. Pull request titles use a conventional prefix. A merge does
  not publish a release: raising VERSION does.
---

# Open a pull request

Base branch is `master`. Never commit on `master`. Never open a pull request against `main`.

## Branch

From the repo root:

```bash
git fetch origin
git checkout -b <type>/<topic> origin/master
```

Every branch is named `<type>/<topic>`. `<type>` is the change type the pull request title will use (see the table below): `feat`, `fix`, `hotfix`, `perf`, `revert`, `docs`, `chore`, `ci`, `test`, `style`, `refactor` or `build`. `<topic>` is short kebab-case (`feat/add-pr-skill`, `fix/drawer-scroll`). CI rejects a pull request whose branch does not start with one of those types (or `factory/`). One branch per change.

## Commits

Match `git log --oneline`: one commit per distinct piece, imperative sentence, period at the end.

```
Add a skill for opening a pull request.
```

- Stage explicit paths. Never `git add -A` or `git add .`.
- Pass the message with a HEREDOC.
- No secrets (`.env`, credentials).
- No `--no-verify`, no force push.
- End the commit message and the PR body with the attribution lines the session gives you, if any.
- Amend only when the user asked, the HEAD commit is yours, and it is not pushed.

## Checks

Before the pull request, run the same checks as CI:

```bash
make check
```

That is ruff and pytest. Fix failures before pushing.

## Pull request

Push only when the user asked to open the pull request:

```bash
git push -u origin HEAD
```

```bash
gh pr create --base master --head <type>/<topic> --title "feat: add a health check." --body "$(cat <<'EOF'
## Summary
- ...

## Test plan
- [ ] ...

EOF
)"
```

Return the pull request URL. Do not merge unless the user asks.

If `gh` is unavailable or unauthenticated, say so and stop; do not work around it.

## Pull request title

The title names the change: a conventional prefix, then an imperative sentence for users. It is what GitHub lists in the release notes. A merge to `master` releases nothing by itself.

`<type>` is one of `feat`, `fix`, `hotfix`, `perf`, `revert`, `docs`, `chore`, `ci`, `test`, `style`, `refactor`, `build`. A scope is allowed: `feat(dashboard): add an overview.`.

## Release

Only a person promotes a version. Do not edit `VERSION` in an ordinary change. To release, open a pull request that raises `VERSION` and nothing else, titled `chore: release 0.37.0.`. After it merges and CI passes on `master`, CI sees a `VERSION` with no tag, and the release workflow tags `vX.Y.Z` at that commit and publishes the GitHub release (notes are the pull requests merged since the last tag), the images, the compose file and the wheels. The Actions run is named with that tag. A merge that leaves `VERSION` alone finds its tag and releases nothing.

Every merge to `master`, release or not, also gets a plain git tag `build-X.Y.Z-N` from the `tag` job in `.github/workflows/ci.yml` once lint, tests and the CLI wheel pass (the `VERSION` at that commit and the workflow's run number). It publishes nothing.
