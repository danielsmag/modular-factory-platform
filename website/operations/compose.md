# Compose services

`docker-compose.yaml` runs the platform for one home repository. Each release attaches it with its version filled in.

| Service | What it does |
| --- | --- |
| `postgres` | The platform database. Not published on the host |
| `mfactory-init` | Writes missing starter files, migrates the database, then exits |
| `mfactory-api` | The API and the web page on `127.0.0.1:${MFACTORY_PORT:-4747}` |
| `mfactory-https` | Serves the page to other machines over https. Off until you [turn it on](/operations/remote-access) |
| `mfactory-worker` | Runs the deployed agent of each job step, and `build` in the sandbox |
| `mfactory-sandbox` | Where a build or a check runs a repository's code |
| `mfactory-egress` | The sandbox's only way to the internet: a proxy to the hosts you allow |
| `mfactory-scheduler` | Turns labelled issues and tickets into jobs |

`docker compose down` stops everything. The database stays in its volume. `docker compose down -v` deletes it: [back it up](/operations/backup) first.

## Scale the worker

Each worker runs one job step at a time. Two run by default. For more, set the number in `.env`, then run `docker compose up -d`:

```bash
MFACTORY_WORKERS=3
```

Every build and check shares the one sandbox. With more workers, give it [more memory and CPUs](/operations/sandbox#memory-and-cpus).

One scheduler copy does the work. A second waits for the first to stop.

## Logs

When something does not start:

```bash
docker compose ps
docker compose logs <service>
```

## A checkout's image

```bash
make image
make sandbox-image
mkdir -p /tmp/home && cd /tmp/home
echo "MFACTORY_UID=$(id -u)" > .env
echo "MFACTORY_FERNET_KEY=$(openssl rand -base64 32 | tr '+/' '-_')" >> .env
echo "MFACTORY_SANDBOX_TOKEN=$(openssl rand -hex 32)" >> .env
echo "MFACTORY_IMAGE=mfactory:dev" >> .env
echo "MFACTORY_SANDBOX_IMAGE=mfactory-sandbox:dev" >> .env
docker compose -f <repo>/deploy/docker-compose.yaml --project-directory . up -d
```

## Next

- [Access from other machines](/operations/remote-access)
- [Backup and restore](/operations/backup)
- [Sandbox](/operations/sandbox)
- [Scheduler](/operations/scheduler)
- [Secrets](/operations/secrets)
