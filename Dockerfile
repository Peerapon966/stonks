# Stage 1: Build Vite + React + TypeScript Frontend (runs natively on build host for fast multi-arch Buildx)
FROM --platform=$BUILDPLATFORM node:20-alpine AS frontend-builder
WORKDIR /app/frontend
COPY frontend/package.json ./
RUN npm install
COPY frontend/ ./
RUN npm run build

# Stage 2: Shared Slim Python Runtime Dependencies (prunes ~60 MB of bundled package test suites)
FROM python:3.12-slim AS python-base
WORKDIR /app

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    STONKS_DATA_DIR=/app/backend/data

COPY backend/requirements.txt ./backend/requirements.txt
RUN pip install --no-cache-dir -r ./backend/requirements.txt \
    && find /usr/local/lib/python3.12/site-packages -type d \( -name "tests" -o -name "__pycache__" \) -prune -exec rm -rf {} + \
    && find /usr/local/lib/python3.12/site-packages -type f \( -name "*.pyc" -o -name "*.pyo" \) -delete

# Optional Test Stage: docker build --target test -t stonks-test . && docker run --rm stonks-test pytest -v
FROM python-base AS test
COPY backend/requirements-dev.txt ./backend/requirements-dev.txt
RUN pip install --no-cache-dir -r ./backend/requirements-dev.txt
COPY backend/ ./backend/
COPY --from=frontend-builder /app/frontend/dist ./frontend/dist
WORKDIR /app/backend

# Stage 3: Final Lean Production Runtime (default build target)
FROM python-base AS runtime
RUN rm -rf /usr/local/lib/python3.12/site-packages/pip* /usr/local/bin/pip*
COPY backend/app/ ./backend/app/
COPY --from=frontend-builder /app/frontend/dist ./frontend/dist

WORKDIR /app/backend
EXPOSE 8000

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
