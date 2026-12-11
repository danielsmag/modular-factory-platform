# cli

`mfactory-cli`: the command line for agents. It is a separate console script in the same image as
`mfactory-api`, run on demand rather than as a service.

```bash
mfactory-cli agents list              # the default agents and the home's, with problems
mfactory-cli agents show reviewer     # the agent after extends is merged: settings and full prompt
mfactory-cli eval reviewer            # run one agent's eval cases
mfactory-cli eval --changed           # only agents whose folder has uncommitted git changes
mfactory-cli eval                     # every agent that has cases
```

It finds the home as the platform does: `MFACTORY_HOME`, else the nearest folder upward with
`platform.toml`. `eval` calls a model, so `ANTHROPIC_API_KEY` must be in the environment. It exits 1
when an agent is under its `pass_rate`, when an agent asked for has problems or no cases, and, for a
plain `eval`, when some agent has problems, so it works as a CI step. `agents list` exits 1 while
there are problems.

In Docker, from the home's folder:

```bash
docker compose run --rm mfactory-cli eval reviewer
```

The `mfactory-cli` service is in the compose file's `tools` profile, so `docker compose up` does not
start it. It reads `ANTHROPIC_API_KEY` from the home's `.env`.

`main` in `__main__.py` is the composition root: it finds the home, builds the loader and, for `eval`,
the LangGraph runner and the scorers, and passes them to the command. A test passes an `EvalRunner`
built from fakes, so no model is called.
