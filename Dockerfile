# syntax=docker/dockerfile:1

FROM node:22-alpine AS web-build
WORKDIR /web
ENV PNPM_HOME=/pnpm
RUN corepack enable && corepack prepare pnpm@10.33.1 --activate
COPY apps/web/package.json apps/web/pnpm-lock.yaml ./
RUN pnpm install --frozen-lockfile
COPY apps/web ./
RUN pnpm build

FROM python:3.12-slim AS app
WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=packages:apps:examples \
    UV_PROJECT_ENVIRONMENT=/app/.venv \
    SILP_WEB_DIR=apps/web/dist
RUN python -m pip install --no-cache-dir uv
COPY . .
RUN uv sync --frozen
COPY --from=web-build /web/dist apps/web/dist

RUN useradd --system --create-home silp \
    && mkdir -p /data/artifacts /data/outbox /data/invented \
    && chown -R silp:silp /app /data
USER silp

EXPOSE 8000 8081 8082
HEALTHCHECK --interval=30s --timeout=5s --start-period=30s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/healthz', timeout=3)" || exit 1

# Compose and systemd-style callers can override CMD. PYTHONPATH is set above.
CMD ["/app/.venv/bin/python", "-m", "silp_api"]
