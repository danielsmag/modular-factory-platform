# deploy

docker-compose for running the services locally, and later the production setup.

Status: the frontend only.

```bash
docker compose -f deploy/docker-compose.yml up --build   # http://127.0.0.1:8484
API_URL=http://host.docker.internal:4748 WEB_PORT=9000 docker compose -f deploy/docker-compose.yml up --build
```

`web` serves the built app with nginx and forwards the dashboard's routes to `API_URL`
(default `http://host.docker.internal:4747`). `packages/api` becomes a second service here.
