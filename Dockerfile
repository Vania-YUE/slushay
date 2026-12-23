# syntax=docker/dockerfile:1

FROM node:22-slim AS frontend-builder
WORKDIR /build/frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend/ ./
ARG VITE_API_BASE_URL=""
ENV VITE_API_BASE_URL=${VITE_API_BASE_URL}
RUN npm run build

FROM python:3.12-slim AS runtime
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    SLUSHAY_DB_PATH=/app/data/slushay.db

RUN apt-get update \
    && apt-get install -y --no-install-recommends ffmpeg ca-certificates \
    && rm -rf /var/lib/apt/lists/* \
    && groupadd --gid 10001 slushay \
    && useradd --uid 10001 --gid 10001 --create-home --shell /usr/sbin/nologin slushay

WORKDIR /app

COPY backend/pyproject.toml /app/backend/pyproject.toml
ARG SLUSHAY_SKIP_LOCAL_ASR=0
RUN python -c "import os, pathlib, tomllib; deps = tomllib.loads(pathlib.Path('/app/backend/pyproject.toml').read_text('utf-8'))['project']['dependencies']; skip = os.environ.get('SLUSHAY_SKIP_LOCAL_ASR') == '1'; deps = [d for d in deps if not (skip and d.lower().startswith('faster-whisper'))]; pathlib.Path('/tmp/requirements.txt').write_text('\n'.join(deps) + '\n', encoding='utf-8')" \
    && pip install --no-cache-dir -r /tmp/requirements.txt \
    && python -c "import av, boto3, fastapi, jwt" \
    && rm -f /tmp/requirements.txt

COPY backend/ /app/backend/
COPY deploy/scripts/hot_backup.py /app/deploy/scripts/hot_backup.py
COPY --from=frontend-builder /build/frontend/dist /app/frontend/dist

RUN mkdir -p /app/data /app/data/backups /app/data/media_cache /app/data/local_s3 /app/data/tmp_audio \
    && chown -R 10001:10001 /app

USER 10001:10001
WORKDIR /app/backend
EXPOSE 8765

HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8765/api/health', timeout=4)" || exit 1

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8765", "--workers", "1", "--proxy-headers", "--forwarded-allow-ips", "*"]
