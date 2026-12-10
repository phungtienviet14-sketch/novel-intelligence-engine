FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy

RUN pip install --no-cache-dir uv==0.12.5

WORKDIR /app

COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev

COPY alembic.ini ./
COPY packages ./packages
COPY apps/api ./apps/api
COPY workers ./workers
COPY migrations ./migrations
COPY prompts ./prompts
COPY configs ./configs

ENV PATH="/app/.venv/bin:$PATH" \
    PYTHONPATH="/app/packages:/app/apps/api/src:/app/workers/src"

RUN useradd --create-home --uid 10001 nie \
    && mkdir -p /app/data \
    && chown -R nie:nie /app/data
USER nie

EXPOSE 8000
CMD ["uvicorn", "nie_api.main:create_app", "--factory", "--host", "0.0.0.0", "--port", "8000"]
