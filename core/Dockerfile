# OpenRole: scheduler, pipeline, notifier and web UI in one container.
# Build: docker compose build (or docker build -t openrole core/)

# --- build: install dependencies and the app into /app/.venv with uv ---
FROM python:3.14-slim AS build

COPY --from=ghcr.io/astral-sh/uv:0.13 /uv /bin/uv
ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=0

WORKDIR /app

# dependencies first, so this layer is cached while only the code changes
COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-dev --no-install-project

COPY README.md ./
COPY src ./src
RUN uv sync --locked --no-dev --no-editable

# --- runtime: only Python and the virtual environment ---
FROM python:3.14-slim

RUN apt-get update \
    && apt-get install -y --no-install-recommends tzdata \
    && rm -rf /var/lib/apt/lists/* \
    && useradd --system --uid 1000 --create-home openrole \
    && mkdir /data \
    && chown openrole /data

COPY --from=build /app/.venv /app/.venv

ENV PATH="/app/.venv/bin:$PATH" \
    PYTHONUNBUFFERED=1 \
    CONFIG_PATH=/data/config.yaml \
    DATABASE_PATH=/data/openrole.db \
    WEB_PORT=6767

USER openrole
WORKDIR /data
VOLUME /data
EXPOSE 6767

HEALTHCHECK --interval=1m --timeout=5s --start-period=30s --retries=3 \
    CMD python -c "import os, urllib.request; urllib.request.urlopen('http://127.0.0.1:' + os.environ.get('WEB_PORT', '6767') + '/health', timeout=4)"

CMD ["openrole", "run"]
