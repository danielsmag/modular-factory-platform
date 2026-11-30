# syntax=docker/dockerfile:1

# ---- build: type-check and bundle the app ----
FROM node:24-alpine AS build
WORKDIR /app
COPY package.json package-lock.json ./
RUN npm ci
COPY . .
RUN npm run build

# ---- serve: static files, and the dashboard's API routes forwarded to the API ----
FROM nginx:1.29-alpine AS serve
# The official image renders /etc/nginx/templates/*.template with the container's environment.
ENV API_URL=http://host.docker.internal:4747
COPY nginx.conf.template /etc/nginx/templates/default.conf.template
COPY --from=build /app/dist /usr/share/nginx/html
EXPOSE 80
HEALTHCHECK --interval=30s --timeout=3s CMD wget -qO /dev/null http://127.0.0.1/ || exit 1
