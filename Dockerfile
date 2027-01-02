# syntax=docker/dockerfile:1
# The mfactory image, as apache/airflow is Airflow's: the API, its MCP tools, the web page it serves, core,
# connections, the agents, the worker that runs them (with LangGraph, which only the worker, the scheduler and mfactory-cli
# import), the scheduler that turns GitHub issues into jobs, and the SDK that pipe and project files import.
# deploy/docker-compose.yaml runs it five ways: `mfactory-init` once, then `mfactory-api`, `mfactory-worker`,
# `mfactory-scheduler` and `mfactory-egress` (the sandbox's proxy, from packages/sandbox).
# The release workflow pushes it to ghcr.io/danielsmag/mfactory:<version>.
# mfactory-cli is not in it: developers install that with pip (packages/cli/README.md).
#
#   docker build -t mfactory:dev .        (from the repository root: the packages are a uv workspace)

# ---- web: the dashboard, built once into static files ----
FROM node:24-alpine AS web
WORKDIR /web
COPY web/package.json web/package-lock.json ./
RUN npm ci
COPY web/ ./
RUN npm run build

# ---- build: the API, the worker, the scheduler and everything they import, without dev tools, into a self-contained .venv ----
FROM python:3.15-slim AS build
COPY --from=ghcr.io/astral-sh/uv:0.13 /uv /usr/local/bin/uv
# The .venv is made where the image keeps it: its scripts name their Python by absolute path.
ENV UV_PYTHON_DOWNLOADS=never UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PROJECT_ENVIRONMENT=/opt/mfactory/.venv
WORKDIR /app
COPY pyproject.toml uv.lock ./
# Every member: uv reads them all to install one from a frozen workspace lock.
COPY packages packages
RUN uv sync --frozen --no-dev --no-editable --package mfactory-api --package mfactory-worker --package mfactory-scheduler --package mfactory-sandbox --extra aws

# ---- run ----
FROM python:3.15-slim
ARG MFACTORY_VERSION=dev
LABEL org.opencontainers.image.source="https://github.com/danielsmag/modular-factory-platform" \
      org.opencontainers.image.description="The mfactory platform: its API and web page, its worker, its scheduler, and mfactory-init." \
      org.opencontainers.image.licenses="GPL-3.0-only" \
      org.opencontainers.image.version="${MFACTORY_VERSION}"
# UID 50000 and group 0, as Airflow's image: compose may run it as the host user (MFACTORY_UID),
# and group 0 keeps /opt/mfactory usable either way.
RUN useradd --uid 50000 --gid 0 --home-dir /opt/mfactory --no-create-home mfactory \
    && mkdir -p /opt/mfactory/home && chown -R 50000:0 /opt/mfactory && chmod -R g+rwX /opt/mfactory
COPY --from=build /opt/mfactory/.venv /opt/mfactory/.venv
COPY --from=web /web/dist /opt/mfactory/ui
# Bound to all interfaces inside the container only; compose publishes it on 127.0.0.1.
ENV PATH="/opt/mfactory/.venv/bin:$PATH" \
    MFACTORY_VERSION="${MFACTORY_VERSION}" \
    MFACTORY_HOME=/opt/mfactory/home \
    MFACTORY_API_HOST=0.0.0.0 \
    MFACTORY_API_PORT=4747 \
    MFACTORY_API_WEB_DIR=/opt/mfactory/ui
USER 50000
WORKDIR /opt/mfactory/home
EXPOSE 4747
HEALTHCHECK --interval=30s --timeout=3s CMD python -c "import urllib.request as u; u.urlopen(u.Request('http://127.0.0.1:4747/api/v1/health'))" || exit 1
CMD ["mfactory-api"]
