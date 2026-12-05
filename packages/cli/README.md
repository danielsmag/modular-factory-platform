# cli

The `mfactory` command line, built with [Click](https://click.palletsprojects.com) (plan D5). One CLI,
built on core: commands only parse arguments and print; the rules live in core.

Status: started.

| Command | What it does |
| --- | --- |
| `mfactory init` | Writes `factory/factory.toml`, `factory/factory.local.toml`, `factory/pipes/` (a YAML starter pipe and a Python example) and `factory/steps/`. Never overwrites a file. |
| `mfactory pipes list` | Every pipe, its file, what it extends, and its digest. |
| `mfactory pipes validate` | Checks every pipe file; exits 1 on any problem, for CI. |
| `mfactory pipes show [NAME] [--format yaml\|json]` | One pipe with what it extends merged in. |
| `mfactory settings [show]` | Every setting, its value, and where the value comes from. |
| `mfactory settings get KEY` / `set KEY VALUE [--local]` | Read or change one setting. |
| `mfactory home init [PATH]` | Writes a home repository: `platform.toml`, `projects/` (a YAML example and a Python one), `.gitignore`, and `docker-compose.yml` with its secrets in `.env` (git-ignored). `docker compose up -d` then runs the platform, installed from the GitHub release of the same version. Never overwrites a file. |
| `mfactory projects list [--tag] [--org] [--team] [--owner] [--json]` | The projects the home follows. Filters repeat: any value of one kind, every kind given. |
| `mfactory start [--host] [--port] [--web-dir] [--no-web]` | Runs the platform for the home repository: the API and the built web page in one process, on `[server]` host and port. Needs `mfactory-cli[server]`. |
| `mfactory projects validate` | Checks `platform.toml` and every subscription file; exits 1 on any problem, for CI. |

`-C PATH` runs a command on another project. Without it, the project is the nearest folder upward with
`factory/factory.toml`, else `.git`. `home` and `projects` commands use the home repository instead:
`MFACTORY_HOME`, else the nearest folder upward (from `-C` or here) with `platform.toml`.

Exit codes: 0 done, 1 problems found (`pipes validate`), 2 the command could not run (a bad setting, an
unknown pipe).

Still to come: `run`, `take`, `release`, `answer`, `eval`, `mcp`.
