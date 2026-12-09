# mfactory

A platform for running agent pipelines: the `mfactory` command line, its core library and its web dashboard.

```bash
uv tool install "mfactory[server]"     # or: pipx install "mfactory[server]"
mfactory home init ~/my-home           # a home repository, with a docker-compose.yml
cd ~/my-home && mfactory start         # http://127.0.0.1:4747
```

Needs Python 3.15 (`uv` fetches one if you have none). `[server]` adds the API and the web page that
`mfactory start` serves; leave it out for a command line that only manages a home. `[aws]` adds the AWS
Secrets Manager store for connections. Pipe files import [`mfactory-sdk`](https://pypi.org/project/mfactory-sdk/),
which is installed on its own.

Source, issues and docs: https://github.com/danielsmag/modular-factory-platform
