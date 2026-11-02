FROM python:3.12-slim

COPY --from=ghcr.io/astral-sh/uv:0.13.5 /uv /usr/local/bin/uv

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_LINK_MODE=copy \
    PATH="/srv/.venv/bin:$PATH"

WORKDIR /srv

# Dependencies first so code changes do not invalidate this layer.
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project

COPY app ./app
COPY alembic.ini ./
COPY alembic ./alembic
RUN uv sync --frozen --no-dev

RUN useradd --system --no-create-home quantis
# ENV=local keeps uploaded spreadsheets here until the background audit finishes
# (LOCAL_UPLOAD_DIR); the non-root runtime user must be able to write to it.
RUN install -d -o quantis -m 0700 /tmp/uploads
USER quantis

# Cloud Run injects PORT (8080); docker-compose overrides it for local use.
ENV PORT=8080
EXPOSE 8080
# exec so uvicorn is PID 1 and receives SIGTERM on Cloud Run scale-down.
CMD ["sh", "-c", "exec uvicorn app.main:app --host 0.0.0.0 --port ${PORT}"]
