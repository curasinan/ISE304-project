# The web client behind nginx, which also passes the paths of the services on (nginx.conf).
# Build it with "docker compose build frontend"; the context is the root of the repository.

FROM node:22.24.0-alpine AS build
WORKDIR /app
# The packages first: this layer is built again only when the lock file changes.
COPY frontend/package.json frontend/package-lock.json ./
RUN --mount=type=cache,target=/root/.npm npm ci --ignore-scripts --no-audit --no-fund
COPY frontend ./
# "true" builds the sample data and the sample accounts in (frontend/README.md).
ARG VITE_ENABLE_MOCKS=false
ARG VITE_MOCK_ASSISTANT=true
# The dashboards that the admin panel links to; empty: "Not connected yet".
ARG VITE_GRAFANA_URL=
ARG VITE_LANGFUSE_URL=
RUN npm run build

# Runs as the user "nginx" and listens on 8080.
FROM nginxinc/nginx-unprivileged:1.31.7-alpine
COPY ops/frontend/nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=build /app/dist /usr/share/nginx/html
HEALTHCHECK --interval=15s --timeout=5s --start-period=30s --start-interval=1s \
    CMD ["wget", "-q", "-O", "/dev/null", "http://127.0.0.1:8080/"]
