# deploy

`docker-compose.yaml` runs the platform for one home repository, as Airflow's compose file does.
Each release attaches it with its version filled in, so users download it rather than copy it
from here. The image it runs is built from the repository's root `Dockerfile` and pushed to
`ghcr.io/danielsmag/mfactory:<version>` by the release workflow.

| Service | What it does |
| --- | --- |
| `postgres` | The platform database (saved connections now, job state later). Not published on the host. |
| `mfactory-init` | Writes the home's missing starter files and migrates the database, then exits. |
| `mfactory-api` | The API and the web page on one port, `127.0.0.1:${MFACTORY_PORT:-4747}`. Starts after `mfactory-init` succeeds. |
| `mfactory-cli` | Not started by `up` (profile `tools`). `docker compose run --rm mfactory-cli eval reviewer` runs an agent's eval cases, and `agents deploy reviewer` runs them and deploys the agent, with `ANTHROPIC_API_KEY` from `.env`. It reaches the API as `mfactory-api`, which is why that name is in `MFACTORY_API_ALLOWED_HOSTS`. |

Try a checkout's image in a scratch home:

```bash
make image                     # docker build -t mfactory:dev .
mkdir -p /tmp/home && cd /tmp/home
echo "MFACTORY_UID=$(id -u)" > .env
echo "MFACTORY_FERNET_KEY=$(openssl rand -base64 32 | tr '+/' '-_')" >> .env
echo "MFACTORY_IMAGE=mfactory:dev" >> .env
docker compose -f <repo>/deploy/docker-compose.yaml --project-directory . up -d
```

For frontend work, Vite's dev server (`cd web && npm run dev`) is quicker than rebuilding the image.
