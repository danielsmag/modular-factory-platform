# cli

`mfactory-cli`: the command line for agents. It is a separate console script in the same image as
`mfactory-api`, run on demand rather than as a service.

```bash
mfactory-cli agents list              # the default agents and the home's, with problems
mfactory-cli agents show reviewer     # the agent after extends is merged: settings and full prompt
mfactory-cli eval reviewer            # run one agent's eval cases
mfactory-cli eval --changed           # only agents whose folder has uncommitted git changes
mfactory-cli eval                     # every agent that has cases
mfactory-cli agents deploy reviewer   # run its evals, then deploy it if they pass
mfactory-cli agents deploy reviewer --skip-evals
```

It finds the home as the platform does: `MFACTORY_HOME`, else the nearest folder upward with
`platform.toml`. `eval` calls a model, so `ANTHROPIC_API_KEY` must be in the environment. It exits 1
when an agent is under its `pass_rate`, when an agent asked for has problems or no cases, and, for a
plain `eval`, when some agent has problems, so it works as a CI step. `agents list` exits 1 while
there are problems.

`eval` and `agents deploy` also talk to the running platform. The address is `MFACTORY_API_URL`
(default `http://127.0.0.1:4747`; the compose service sets `http://mfactory-api:4747`).

- `eval` posts each report, so the Evals page can show it. A platform that is not running is a warning,
  not a failure; `--no-report` skips it.
- `agents deploy` asks the platform what is live first, so it runs no evals for a draft that is already
  deployed. Then it runs the evals, posts the run, and asks the platform to deploy the draft with that
  run's id. A failing run is posted too but nothing is deployed, and the exit code is 1.
  `--skip-evals` deploys without running them. A default agent cannot be deployed: it is always live.
- `agents list` adds the DEPLOYED and STATUS columns when the platform answers.

In Docker, from the home's folder:

```bash
docker compose run --rm mfactory-cli eval reviewer
docker compose run --rm mfactory-cli agents deploy reviewer
```

The `mfactory-cli` service is in the compose file's `tools` profile, so `docker compose up` does not
start it. It reads `ANTHROPIC_API_KEY` from the home's `.env`.

`main` in `__main__.py` is the composition root: it finds the home, builds the loader and, for `eval`,
the LangGraph runner and the scorers, and passes them to the command. A test passes an `EvalRunner`
built from fakes, so no model is called.
