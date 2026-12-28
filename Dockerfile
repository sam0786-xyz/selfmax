# Stage 1: build the dashboard as static files.
FROM node:22-slim AS dashboard
WORKDIR /dashboard
COPY dashboard/package.json dashboard/package-lock.json ./
RUN npm ci
COPY dashboard/ ./
RUN npm run build

# Stage 2: the FastAPI app, serving the dashboard from dashboard/out.
FROM python:3.13-slim
RUN apt-get update && apt-get install -y --no-install-recommends tesseract-ocr tesseract-ocr-eng && apt-get clean
COPY --from=ghcr.io/astral-sh/uv:0.12 /uv /usr/local/bin/uv
WORKDIR /srv
COPY pyproject.toml uv.lock ./
# Compiled at build time: the container runs as nobody, so imports could never be cached and each cold start recompiled them.
ENV UV_COMPILE_BYTECODE=1
RUN uv sync --locked --no-dev --no-install-project
COPY app/ app/
RUN .venv/bin/python -m compileall -q app
COPY --from=dashboard /dashboard/out dashboard/out
ENV PATH="/srv/.venv/bin:$PATH" PYTHONUNBUFFERED=1
USER nobody
# --no-access-log: uvicorn's access log records query strings; app.main logs paths only.
CMD ["sh", "-c", "exec uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8080} --no-access-log"]
