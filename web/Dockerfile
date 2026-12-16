# syntax=docker/dockerfile:1
# The mfactory web page, built once into static files and served by nginx. The platform's API is a
# separate service (the root Dockerfile): this one answers the page itself and forwards the routes the
# page asks its own origin for (/api, /mcp, /projects, /queue.json, /planner.json, /jobs/) to
# `mfactory-api:4747`, so the browser, `claude mcp add` and mfactory-cli still use one address.
# deploy/docker-compose.yaml runs it as `mfactory-web`. The release workflow pushes it to
# ghcr.io/danielsmag/mfactory-web:<version>.
#
#   docker build -f web/Dockerfile -t mfactory-web:dev .        (from the repository root)

FROM node:24-alpine AS build
WORKDIR /web
COPY web/package.json web/package-lock.json ./
RUN npm ci
COPY web/ ./
RUN npm run build

FROM nginxinc/nginx-unprivileged:stable-alpine
ARG MFACTORY_VERSION=dev
LABEL org.opencontainers.image.source="https://github.com/danielsmag/modular-factory-platform" \
      org.opencontainers.image.description="The mfactory web page, served by nginx in front of mfactory-api." \
      org.opencontainers.image.licenses="GPL-3.0-only" \
      org.opencontainers.image.version="${MFACTORY_VERSION}"
COPY web/nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=build /web/dist /usr/share/nginx/html
EXPOSE 8080
HEALTHCHECK --interval=30s --timeout=3s CMD wget -q -O /dev/null http://127.0.0.1:8080/ || exit 1
