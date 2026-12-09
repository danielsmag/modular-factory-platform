# mfactory

A platform for running agent pipelines: the `mfactory` command line, its core library and its web dashboard.

```bash
uv tool install --python 3.15 "mfactory[server]"     # or, with Python 3.15 installed: pipx install "mfactory[server]"
mfactory home init ~/my-home           # a home repository, with a docker-compose.yml
cd ~/my-home && mfactory start         # http://127.0.0.1:4747
```

Needs Python 3.15. With `--python 3.15`, `uv` downloads it if you have none; without the flag it uses the Python it finds first
and refuses when that is older. `[server]` adds the API and the web page that
`mfactory start` serves; leave it out for a command line that only manages a home. `[aws]` adds the AWS
Secrets Manager store for connections. Pipe files import [`mfactory-sdk`](https://pypi.org/project/mfactory-sdk/),
which is installed on its own.

Source, issues and docs: https://github.com/danielsmag/modular-factory-platform
