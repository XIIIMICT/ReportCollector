ARG PYTHON_VERSION=3.15
FROM ghcr.io/astral-sh/uv:python${PYTHON_VERSION}-alpine AS base
WORKDIR /app
ENV UV_COMPILE_BYTECODE=1 \
    UV_PYTHON_DOWNLOADS=0 \
    UV_LINK_MODE=copy

FROM base AS deps
COPY pyproject.toml uv.lock ./
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev --no-install-project \
    --allow-insecure-host pypi.org \
    --allow-insecure-host files.pythonhosted.org

FROM python:${PYTHON_VERSION}-alpine AS pre-prod
WORKDIR /app
ENV PYTHONUNBUFFERED=1 \
    PATH="/app/.venv/bin:$PATH"

ARG BACKEND_PORT=8000
ENV BACKEND_PORT=${BACKEND_PORT}

RUN addgroup -S appgroup && adduser -S -G appgroup -D appuser && \
    mkdir -p /app/logs && \
    chown -R appuser:appgroup /app

COPY --chown=appuser:appgroup src/ src/
COPY --chown=appuser:appgroup --from=deps /app/.venv/ ./.venv/
USER appuser

FROM pre-prod AS dev
CMD ["sh", "-c", "exec granian --interface asgi --reload --reload-ignore-dirs logs src.main:app --host 0.0.0.0 --port \"$BACKEND_PORT\""]

FROM pre-prod AS prod
# The one-off migration container uses the SAME image as the deployed app: no
# separate migrate target/tag to build or pull. Alembic and the runtime import
# graph are already in .venv/src from pre-prod; only the revision files and the
# Alembic config were missing. Adding them here costs a few KB. `dev` stays lean
# (it derives from pre-prod); the migration smoke builds the `prod` target.
COPY --chown=appuser:appgroup migrations/ migrations/
COPY --chown=appuser:appgroup alembic.ini ./
CMD ["sh", "-c", "exec granian --interface asgi src.main:app --host 0.0.0.0 --port \"$BACKEND_PORT\""]
