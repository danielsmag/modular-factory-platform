# syntax=docker/dockerfile:1
# Built from the repository root, because the API is a member of the uv workspace:
#   docker build -f packages/api/Dockerfile .      (compose does this)

# ---- build: install the API and core, without dev tools, into a self-contained .venv ----
FROM python:3.15-slim AS build
COPY --from=ghcr.io/astral-sh/uv:0.13 /uv /usr/local/bin/uv
ENV UV_PYTHON_DOWNLOADS=never UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy
WORKDIR /app
COPY pyproject.toml uv.lock ./
COPY packages/sdk packages/sdk
COPY packages/core packages/core
COPY packages/api packages/api
RUN uv sync --frozen --no-dev --no-editable --package mfactory-api

# ---- run ----
FROM python:3.15-slim
COPY --from=build /app/.venv /app/.venv
ENV PATH="/app/.venv/bin:$PATH"
# Bound to all interfaces inside the container only; compose publishes it on 127.0.0.1.
ENV MFACTORY_API_HOST=0.0.0.0 MFACTORY_API_PORT=4747
EXPOSE 4747
HEALTHCHECK --interval=30s --timeout=3s CMD python -c "import urllib.request as u; u.urlopen(u.Request('http://127.0.0.1:4747/api/v1/health'))" || exit 1
CMD ["mfactory-api"]
