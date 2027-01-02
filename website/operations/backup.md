# Backup and restore

Back up before every upgrade, and on a schedule. An upgrade changes the database, and an older release does not start on a newer database.

## What to keep

| What | Holds |
| --- | --- |
| the database | users, teams, desks, jobs and their runs, deployed agents, saved connections |
| `.env` | `MFACTORY_FERNET_KEY`, without which the saved connections in the database cannot be read, and the other secrets |
| `docker-compose.yaml` | the release that the database belongs to |
| the home's other files | `platform.toml`, `projects/`, `agents/`, `policies/`. Keep them in git, and push |

Not in this backup: connections kept in AWS Secrets Manager, and the folder in `MFACTORY_CERTS`. The sandbox's workspaces need none.

## Back up

In the home folder, while the platform runs:

```bash
B=~/mfactory-backups/$(date +%F-%H%M)
mkdir -p -m 700 "$B"
docker compose exec -T postgres pg_dump -U mfactory -Fc mfactory > "$B/mfactory.dump"
cp -p .env docker-compose.yaml "$B/"
docker compose exec -T postgres pg_restore --list < "$B/mfactory.dump" > /dev/null && echo "backup is readable"
```

Copy the folder to another machine.

::: warning The backup holds secrets
Whoever has both the dump and `.env` can read every saved connection. Limit who can read the folder, or keep `.env` apart, in your company's password manager.
:::

## Restore

This **deletes the platform's present database** and puts the backup in its place. In the home folder, with `B` set to the backup's folder:

```bash
docker compose down
cp -p "$B/.env" "$B/docker-compose.yaml" .
docker compose up -d --wait postgres
docker compose exec -T postgres dropdb -U mfactory --if-exists --force mfactory
docker compose exec -T postgres createdb -U mfactory mfactory
docker compose exec -T postgres pg_restore -U mfactory -d mfactory --exit-on-error < "$B/mfactory.dump"
docker compose up -d
```

The same commands go back to the release before an upgrade: the saved `docker-compose.yaml` names it. On a new machine, clone the home's repository first, then run them there.

Then sign in, and test a connection under Settings → Connections: that shows the key and the database belong together.

::: warning What a restore does not undo
Comments, branches, pull requests and merges made since the backup stay on GitHub and Jira. A job that was running then goes on from where the backup has it, and may do a step again. Look over the open jobs after a restore.
:::

Try a restore once before you need it, in a copy of the home on another machine. A copy with the same connections also works on the same issues, so start only the page there: `docker compose up -d mfactory-api`.

## Next

- [Upgrade](/get-started/upgrade)
- [Secrets](/operations/secrets)
