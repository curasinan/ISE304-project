# The AI service. Build and start it with "docker compose up --build" (docs/deploy.md).

FROM ghcr.io/astral-sh/uv:0.14.0 AS uv

FROM python:3.12-slim-trixie AS build
COPY --from=uv /uv /bin/uv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_NO_DEV=1 UV_PYTHON_DOWNLOADS=never
WORKDIR /app
# The packages first: this layer is built again only when the lock file changes.
COPY pyproject.toml uv.lock ./
RUN --mount=type=cache,target=/root/.cache/uv uv sync --locked --no-install-project
COPY README.md ./
COPY src ./src
RUN --mount=type=cache,target=/root/.cache/uv uv sync --locked --no-editable

FROM python:3.12-slim-trixie
RUN useradd --uid 10001 --no-create-home --shell /usr/sbin/nologin tacticlens \
    && install --directory --owner=tacticlens /app/data
WORKDIR /app
COPY --from=build /app/.venv ./.venv
COPY config ./config
# LiteLLM would otherwise download its price table from GitHub at every start. The prices
# that count are in config/models.toml.
ENV PATH=/app/.venv/bin:$PATH PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 \
    LITELLM_LOCAL_MODEL_COST_MAP=True
USER tacticlens
EXPOSE 8000
# The usage database (SQLite) has to outlive the container.
VOLUME /app/data
# One process on purpose: the numbers of /metrics and the SQLite file belong to it.
CMD ["uvicorn", "--factory", "tacticlens_ai.main:create_app", \
     "--host", "0.0.0.0", "--port", "8000", \
     "--log-config", "config/logging.json", "--no-access-log", \
     "--timeout-graceful-shutdown", "20"]
HEALTHCHECK --interval=15s --timeout=5s --start-period=30s --start-interval=2s \
    CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=4)"]
