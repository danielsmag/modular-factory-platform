# cli

`mfactory-cli`: the command line for agents. You install it with pip, on the machine where you edit the
home repository. It is not in the platform's image or its compose file: the platform runs in Docker,
and this runs next to your files, with your shell's environment and your git.

```bash
pip install mfactory-cli                # Python 3.12 or newer
uvx mfactory-cli agents list            # or run it without installing
```

```bash
mfactory-cli agents list              # the default agents and the home's, with problems
mfactory-cli agents show reviewer     # the agent after extends is merged: settings and full prompt
mfactory-cli eval reviewer            # run one agent's eval cases
mfactory-cli eval --changed           # only agents whose folder has uncommitted git changes
mfactory-cli eval                     # every agent that has cases
mfactory-cli agents deploy reviewer   # run its evals, then deploy it if they pass
mfactory-cli agents deploy reviewer --skip-evals
```

Run it in the home repository's folder. It finds the home as the platform does: `MFACTORY_HOME`, else
the nearest folder upward with `platform.toml`. It exits 1 when an agent is under its `pass_rate`, when
an agent asked for has problems or no cases, and, for a plain `eval`, when some agent has problems, so
it works as a CI step. `agents list` exits 1 while there are problems. `eval --changed` runs `git`.

| Variable | Default |
| --- | --- |
| `MFACTORY_HOME` | the nearest folder upward from the current one that has `platform.toml` |
| `MFACTORY_API_URL` | `http://127.0.0.1:4747`, the port the compose file publishes. Set it when you changed `MFACTORY_PORT` |
| `MFACTORY_USERNAME`, `MFACTORY_PASSWORD` | The user `deploy` and `eval` sign in as, when the platform has sign-in on (it has by default) |
| `ANTHROPIC_API_KEY` | none. `eval` and `agents deploy` call the agent's model with it. Export it in your shell: the CLI does not read the home's `.env` |

## Skills for your coding tool

`skills install` teaches Claude Code, Codex and Cursor how to work with the platform
([ADR 0031](../../docs/adr/0031-skills-kit.md)):

```bash
mfactory-cli skills install                         # asks which tool you use, and where to install
mfactory-cli skills install --tool claude --user    # asks nothing. A script has to say both
mfactory-cli skills install --tool cursor --tool codex --home
mfactory-cli skills update                          # after upgrading the CLI: every copy, in both places
```

| `--tool` | Folder |
| --- | --- |
| `claude` | `.claude/skills` |
| `cursor` | `.cursor/skills`. None of its own when `claude` is chosen too: Cursor reads that folder |
| `codex` | `.agents/skills` |

`--user` puts them in your own folder (`~/.claude/skills`), for you, in every repository. It needs no home. `--home` puts
them in the home repository: commit them, and the team has them there.

| Skill | For |
| --- | --- |
| `mfactory-ask` | questions about projects, pipes, jobs, runs and policies. It only reads |
| `mfactory-jobs` | starting, following, unblocking and finishing jobs |
| `mfactory-debug-job` | finding why a job or a step failed |
| `mfactory-write-agent` | writing, evaluating and deploying an agent, in the home |
| `mfactory-write-pipe` | writing a pipe, in a project's repository |
| `mfactory-setup-home` | installing the platform, and a home's projects, connections, settings and policies |

A new home has them already: `mfactory-init` writes them when it makes one.

They use the platform's [MCP server](../mcp/README.md), and `install` prints how to add it to your tool. No token is
written anywhere.

`update` leaves a file that you changed, names it, and exits 1; `--force` replaces it. A skill you deleted stays deleted
until the next `install`. `.mfactory-skills.json`, next to the skills, is how it knows: commit it too. `agents list` warns
when installed skills are from another release than the CLI.

## The platform

`eval` and `agents deploy` also talk to the running platform.

- `eval` posts each report, so the Evals page can show it. A platform that is not running is a warning,
  not a failure; `--no-report` skips it.
- `agents deploy` asks the platform what is live first, so it runs no evals for a draft that is already
  deployed. Then it runs the evals, posts the run, and asks the platform to deploy the draft with that
  run's id. A failing run is posted too but nothing is deployed, and the exit code is 1.
  `--skip-evals` deploys without running them. A default agent cannot be deployed: it is always live.
- `agents list` adds the DEPLOYED and STATUS columns when the platform answers.

The platform loads the draft from its own mounted copy of the home, so deploying sends no files.

## Versions

Install the version the platform runs. The default agents ship inside `mfactory-agents`, and the CLI and
the platform each have their own copy, so on different releases an agent that extends a default hashes
differently on the two sides, and the platform refuses an eval run made on the other. `agents deploy`
warns when the versions differ. The platform's version is at `/api/v1/health`:

```bash
curl http://127.0.0.1:4747/api/v1/health      # {"status":"ok","version":"0.22.0"}
pip install mfactory-cli==0.22.0
```

Each release publishes `mfactory-sdk` and `mfactory-cli` at one version. For now the CLI's wheel carries
`mfactory-core` and `mfactory-agents` inside it (`scripts/bundle_cli.py` builds it) and depends on the SDK
at exactly that version, so `pip install mfactory-cli==X` is the code of release X, and `pip list` shows
no `mfactory-core` or `mfactory-agents`.

## Code

The command line is a [Typer](https://typer.tiangolo.com) app. `main` in `__main__.py` is the composition
root: it builds the app around the environment, the `EvalRunner` and the platform client it was given, and
each command, when it runs, finds the home, loads the agents and, for `eval`, builds the LangGraph runner
and the scorers. A test passes an `EvalRunner` built from fakes and a fake platform, so no model and no
server are involved. Shell completion is off (`add_completion=False`).

The CLI and the packages it needs (`mfactory-sdk`, `mfactory-core`, `mfactory-agents`) support Python
3.12 and newer, and ruff checks them as 3.12 code. The API, connections and MCP packages run only in the
image, on 3.15. In the repository the three CLI packages stay separate, as the image uses core and agents
without the CLI; only the published wheel bundles them. CI builds that wheel as a release does, installs it
into an empty 3.12 and runs the tests against the installed copy.
