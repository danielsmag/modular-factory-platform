# syntax=docker/dockerfile:1
# The sandbox image: where a job's build and checks run the repository's code, apart from every secret.
# deploy/docker-compose.yaml runs it as the `mfactory-sandbox` service, on a network the database is not on, with no
# secret but its own token. It carries Python, Node, git and a C toolchain, which most repositories' tests need. A
# project that needs more (Go, Java) builds FROM it and sets MFACTORY_SANDBOX_IMAGE in .env:
#
#   FROM ghcr.io/danielsmag/mfactory-sandbox:<version>
#   RUN apt-get update && apt-get install -y --no-install-recommends golang && rm -rf /var/lib/apt/lists/*
#
# The release workflow pushes it to ghcr.io/danielsmag/mfactory-sandbox:<version>.
#
#   docker build -f sandbox/Dockerfile -t mfactory-sandbox:dev .        (from the repository root)

FROM node:24-slim AS node

FROM python:3.15-slim
ARG MFACTORY_VERSION=dev
LABEL org.opencontainers.image.source="https://github.com/danielsmag/modular-factory-platform" \
      org.opencontainers.image.description="The mfactory sandbox: workspaces where a job's build and checks run a repository's code." \
      org.opencontainers.image.licenses="GPL-3.0-only" \
      org.opencontainers.image.version="${MFACTORY_VERSION}"
# util-linux has prlimit, which limits each command. tini is process 1: it reaps what a killed command leaves behind.
RUN apt-get update \
    && apt-get install -y --no-install-recommends build-essential ca-certificates git tini util-linux \
    && rm -rf /var/lib/apt/lists/*
COPY --from=node /usr/local/bin/node /usr/local/bin/node
COPY --from=node /usr/local/lib/node_modules /usr/local/lib/node_modules
RUN ln -s ../lib/node_modules/npm/bin/npm-cli.js /usr/local/bin/npm \
    && ln -s ../lib/node_modules/npm/bin/npx-cli.js /usr/local/bin/npx
COPY packages/sandbox /tmp/mfactory-sandbox
RUN pip install --no-cache-dir --root-user-action=ignore /tmp/mfactory-sandbox && rm -rf /tmp/mfactory-sandbox
# It runs as root, because it gives each workspace a Unix user of its own and runs the workspace's commands as that
# user. Compose drops every capability but the five that needs (see deploy/docker-compose.yaml).
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
EXPOSE 8790
ENTRYPOINT ["tini", "--"]
HEALTHCHECK --interval=30s --timeout=3s CMD python -c "import urllib.request as u; u.urlopen('http://127.0.0.1:8790/health')" || exit 1
CMD ["mfactory-sandbox"]
