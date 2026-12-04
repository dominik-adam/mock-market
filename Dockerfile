# syntax=docker/dockerfile:1
# Built in CI for linux/arm64 (the VPS is ARM). Three stages:
#   web   - builds the React frontend (Vite) into static files
#   deps  - installs the locked Python dependencies into a venv
#   final - small Alpine image: venv + built frontend, non-root, SQLite in /data

FROM node:24-alpine AS web
WORKDIR /web
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
RUN npm run build

FROM python:3.12-alpine AS deps
COPY --from=ghcr.io/astral-sh/uv:0.13.10 /uv /usr/local/bin/uv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never UV_PROJECT_ENVIRONMENT=/app/.venv
WORKDIR /src
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project
COPY src ./src
RUN uv sync --frozen --no-dev --no-editable

FROM python:3.12-alpine
RUN adduser -D -H -u 10001 app && mkdir -p /data && chown app:app /data
COPY --from=deps /app/.venv /app/.venv
COPY --from=web /web/dist /app/web
ENV PATH=/app/.venv/bin:$PATH \
    PYTHONUNBUFFERED=1 \
    MM_DATA_DIR=/data \
    MM_STATIC_DIR=/app/web \
    # Only Caddy can reach the container (published on 127.0.0.1 only), and Caddy sets
    # X-Forwarded-For itself, so the forwarded client address can be trusted.
    FORWARDED_ALLOW_IPS=*
USER app
VOLUME /data
EXPOSE 8080
HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
  CMD wget -qO- http://127.0.0.1:8080/health >/dev/null || exit 1
# One worker on purpose: live prices, the SSE fan-out and the limit-order engine live in this process.
CMD ["uvicorn", "mock_market.main:app", "--host", "0.0.0.0", "--port", "8080", "--proxy-headers", "--no-server-header", "--no-access-log", "--timeout-graceful-shutdown", "5"]
