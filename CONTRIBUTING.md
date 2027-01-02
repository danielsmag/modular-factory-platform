# Contributing

You need [uv](https://docs.astral.sh/uv/), Node.js for the web page, and Docker for the images and a database.

```bash
make install              # the Python packages and the dev tools, into .venv
(cd web && npm install)   # the web page
make check                # ruff and pytest
```

The [README](README.md#the-frontend) says how to run the API and the page from a checkout, and
[deploy/README.md](deploy/README.md) how to run the whole platform from a local image.

## A change

1. Branch from `master` as `<type>/<topic>`, such as `fix/drawer-scroll`. The types are `feat`, `fix`, `hotfix`, `perf`,
   `revert`, `docs`, `chore`, `ci`, `test`, `style`, `refactor` and `build`. CI rejects other names.
2. Follow [AGENTS.md](AGENTS.md). It is written for coding agents, and its rules are the same for people.
3. Run `make check`, and `npm run build` in `web/` if you changed the page.
4. Open a pull request into `master`, titled as `<type>: an imperative sentence.`, such as
   `fix: keep the drawer's scroll position.`. The title goes into the release notes.

Merging does not publish a release. Only a pull request that raises `VERSION` does.

## Coding agents

- `AGENTS.md` holds the instructions. `CLAUDE.md` imports it for Claude Code. Change `AGENTS.md`, so that every tool gets
  the change.
- `.claude/` holds the skills, the shared permissions and the lint hook. Your own settings go in
  `.claude/settings.local.json`, which git ignores.
- `.mcp.json` connects Claude Code to a platform you run yourself. Make a token on the page (your name at the top
  right, API tokens), and set it in the shell you start Claude Code from:

  ```bash
  export MFACTORY_API_TOKEN=mfp_...
  export MFACTORY_API_URL=http://127.0.0.1:4747   # only if yours is elsewhere
  ```

  If you don't use it, turn the server down when Claude Code asks.
