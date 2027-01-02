# Upgrade

Each release publishes the image, the sandbox image, `docker-compose.yaml`, `mfactory-sdk` and `mfactory-cli` at one version.

## Platform

In the home folder:

1. Read the release notes. The database is upgraded at the start, and there is no way back without a backup.
2. [Back up](/operations/backup) the database, `.env` and `docker-compose.yaml`.
3. Download the newer release's compose file.
4. Start it.

```bash
curl -LfO https://github.com/danielsmag/modular-factory-platform/releases/latest/download/docker-compose.yaml
docker compose up -d
```

`mfactory-init` brings the schema to the latest revision before the API starts. To go back to the release before, [restore](/operations/backup#restore) the backup.

## CLI and SDK

Install the same version the platform runs. The platform's version is at `/api/v1/health`:

```bash
curl http://127.0.0.1:4747/api/v1/health      # {"status":"ok","version":"X.Y.Z"}
pip install mfactory-cli==X.Y.Z
pip install "mfactory-sdk==X.Y.Z"
```

::: warning Match the CLI to the platform
Default agents ship inside the platform and inside the CLI. On different releases an agent that extends a default hashes differently on the two sides, and the platform refuses an eval run made on the other.
:::

## Skills

After upgrading the CLI:

```bash
mfactory-cli skills update
```

`update` leaves a file you changed, names it, and exits 1. `--force` replaces it.

## Next

- [Backup and restore](/operations/backup)
- [Compose services](/operations/compose)
- [Secrets](/operations/secrets)
