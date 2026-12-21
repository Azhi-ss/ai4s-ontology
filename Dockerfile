# syntax=docker/dockerfile:1.7
# Multi-arch (linux/amd64 & linux/arm64) image for Ontology Workbench.
# Runs FastAPI + built Vite frontend + Linux bubblewrap (bwrap) sandbox.

FROM node:22-slim AS frontend-builder
WORKDIR /build/frontend

COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci

COPY frontend/ ./
RUN npm run build


FROM python:3.12-slim AS runtime

RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        bubblewrap \
        ca-certificates \
        curl \
        git \
        poppler-utils \
        ripgrep \
    && rm -rf /var/lib/apt/lists/* \
    && git config --system safe.directory '*'

WORKDIR /app

COPY backend/pyproject.toml /app/backend/pyproject.toml
COPY backend/workbench /app/backend/workbench
# Editable install preserves /app/backend/workbench as package source so
# non-.py assets (prompt.md, skills/**) and repo_root (/app) resolve reliably.
RUN pip install --no-cache-dir -e /app/backend

COPY --from=frontend-builder /build/frontend/dist /app/frontend/dist
COPY --from=frontend-builder /build/frontend/node_modules/echarts/dist/echarts.min.js /app/assets/echarts.min.js

RUN mkdir -p /data /corpus

ENV PYTHONUNBUFFERED=1 \
    ONTOLOGY_DATA_DIR=/data \
    ONTOLOGY_CORPUS_DIR=/corpus \
    WORKBENCH_FRONTEND_DIST_DIR=/app/frontend/dist \
    WORKBENCH_ECHARTS_PATH=/app/assets/echarts.min.js \
    WORKBENCH_AUTH_ENABLED=true

EXPOSE 8000

HEALTHCHECK --interval=15s --timeout=5s --start-period=15s --retries=5 \
    CMD curl -fsS http://127.0.0.1:8000/api/v1/health >/dev/null || exit 1

# Single worker is required because SQLite state, local Git governance repo,
# and the in-memory extraction job lock are single-process.
CMD ["uvicorn", "workbench.main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1", "--proxy-headers", "--forwarded-allow-ips", "*"]
