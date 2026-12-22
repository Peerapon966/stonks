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

# Stage 3: Final Ultra-Lean Alpine Non-Root Production Runtime (~55 MB total)
FROM python:3.12-alpine AS runtime
WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    STONKS_DATA_DIR=/app/backend/data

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
    && find /usr/local/lib/python3.12 -type f \( -name "*.pyc" -o -name "*.pyo" \) -delete \
    && addgroup -S stonks \
    && adduser -S -G stonks stonks \
    && mkdir -p /app/backend/data \
    && chown -R stonks:stonks /app

COPY --from=python-deps /install /usr/local
COPY --chown=stonks:stonks backend/app/ ./backend/app/
COPY --chown=stonks:stonks --from=frontend-builder /app/frontend/dist ./frontend/dist

WORKDIR /app/backend
USER stonks
EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/api/health', timeout=3)" || exit 1

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--ws", "wsproto"]
