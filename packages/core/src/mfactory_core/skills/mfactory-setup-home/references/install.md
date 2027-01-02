# Install the platform

It needs Docker with Compose. In a new, empty folder, which becomes the home:

```bash
git init
curl -LfO https://github.com/danielsmag/modular-factory-platform/releases/latest/download/docker-compose.yaml
echo "MFACTORY_UID=$(id -u)" > .env
echo "MFACTORY_FERNET_KEY=$(openssl rand -base64 32 | tr '+/' '-_')" >> .env
echo "MFACTORY_SANDBOX_TOKEN=$(openssl rand -hex 32)" >> .env
docker compose up -d
```

**Never run the `.env` lines over an existing `.env`.** `MFACTORY_FERNET_KEY` decrypts the saved connections: with a new key
they are lost. Have the user keep a copy of it somewhere safe.

The first start writes the starter files and these skills, and makes the user `admin`. Its password is
`MFACTORY_ADMIN_PASSWORD` in `.env`: tell the user where it is, and do not print it. The page is on
http://127.0.0.1:4747, or the port in `MFACTORY_PORT`.

Only this machine can open the page. To open it to a team, set `MFACTORY_DOMAIN` (the name others use) and
`COMPOSE_PROFILES=https` in `.env` and run `docker compose up -d`. Certificates and proxies:
https://danielsmag.github.io/modular-factory-platform/operations/remote-access

When something does not start: `docker compose ps`, then `docker compose logs <service>`.

To upgrade, back up first:

```bash
B=~/mfactory-backups/$(date +%F-%H%M) && mkdir -p -m 700 "$B"
docker compose exec -T postgres pg_dump -U mfactory -Fc mfactory > "$B/mfactory.dump"
cp -p .env docker-compose.yaml "$B/"
```

Then download the newer release's `docker-compose.yaml`, run `docker compose up -d`, install the same version of
`mfactory-cli`, and run `mfactory-cli skills update`. Read the release notes first: the database is upgraded at the start,
and the only way back is to restore the backup:
https://danielsmag.github.io/modular-factory-platform/operations/backup
