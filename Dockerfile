# Stage 1: Build Vite + Preact + TypeScript Frontend (runs natively on build host for fast multi-arch Buildx)
FROM --platform=$BUILDPLATFORM node:20-alpine AS frontend-builder
WORKDIR /app/frontend
COPY frontend/package.json frontend/package-lock.json* ./
RUN if [ -f package-lock.json ]; then npm ci; else npm install; fi
COPY frontend/ ./
RUN npm run build

# Stage 2: Install 100% Pure-Python Runtime Dependencies (no FastAPI/Pydantic/uvloop/C-extension bloat)
FROM python:3.12-alpine AS python-deps
WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    STONKS_DATA_DIR=/app/backend/data

COPY backend/requirements.txt ./backend/requirements.txt
RUN pip install --no-cache-dir --prefix=/install -r ./backend/requirements.txt \
    && find /install -type d \( -name "tests" -o -name "__pycache__" \) -prune -exec rm -rf {} + \
    && find /install -type f \( -name "*.pyc" -o -name "*.pyo" \) -delete

# Optional Test Stage: docker build --target test -t stonks-test . && docker run --rm stonks-test pytest -v
FROM python:3.12-alpine AS test
WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 STONKS_DATA_DIR=/app/backend/data
COPY --from=python-deps /install /usr/local
COPY backend/requirements.txt backend/requirements-dev.txt ./backend/
RUN pip install --no-cache-dir -r ./backend/requirements-dev.txt
COPY backend/ ./backend/
COPY --from=frontend-builder /app/frontend/dist ./frontend/dist
WORKDIR /app/backend

# Stage 3a: Prune CPython stdlib/pip/caches in a builder stage so Stage 3b copies zero OverlayFS whiteouts
FROM python:3.12-alpine AS runtime-prep
WORKDIR /app
COPY --from=python-deps /install /usr/local
RUN rm -rf \
      /usr/local/lib/python3.12/site-packages/pip* \
      /usr/local/lib/python3.12/site-packages/wheel* \
      /usr/local/lib/python3.12/site-packages/setuptools* \
      /usr/local/bin/pip* \
      /usr/local/lib/python3.12/ensurepip \
      /usr/local/lib/python3.12/idlelib \
      /usr/local/lib/python3.12/tkinter \
      /usr/local/lib/python3.12/turtledemo \
      /usr/local/lib/python3.12/pydoc_data \
      /usr/local/lib/python3.12/test \
      /usr/local/include \
      /usr/local/share/man \
    && find /usr/local/lib/python3.12 -type f \( -name "*.pyc" -o -name "*.pyo" \) -delete \
    && addgroup -g 10001 stonks \
    && adduser -D -H -u 10001 -G stonks -s /sbin/nologin stonks \
    && mkdir -p /app/backend/data \
    && chown -R 10001:10001 /app

COPY --chown=10001:10001 backend/app/ ./backend/app/
COPY --chown=10001:10001 --from=frontend-builder /app/frontend/dist ./frontend/dist

# Stage 3b: Final Squashed Non-Root Production Runtime (reclaims ~15+ MB of OverlayFS whiteouts)
FROM scratch AS runtime
COPY --from=runtime-prep / /
ENV PATH=/usr/local/bin:/usr/local/sbin:/usr/sbin:/usr/bin:/sbin:/bin \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    STONKS_DATA_DIR=/app/backend/data

WORKDIR /app/backend
USER 10001:10001
EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/api/health', timeout=3)" || exit 1

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--ws", "wsproto"]
