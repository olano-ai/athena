# Athena core API and step worker (ADR-0051, ADR-0052).
# Built from the repository root, so the image can include prompts/:
#   docker build -f services/core/Dockerfile .
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy

COPY --from=ghcr.io/astral-sh/uv:0.11.32 /uv /usr/local/bin/uv

WORKDIR /app
COPY services/core/pyproject.toml services/core/uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project
COPY services/core/athena ./athena
COPY services/core/migrations ./migrations
COPY services/core/alembic.ini ./
COPY services/core/scripts ./scripts
COPY services/core/config ./config
COPY prompts ./prompts
COPY layouts ./layouts
RUN uv sync --frozen --no-dev

# Headless Chromium for the layout compositor (ADR-0013, ADR-0052): the headless shell only, with
# its system libraries, the fonts a template falls back to when a web font does not load, and ffmpeg
# for joining the shots of a multi-shot reel (ADR-0038).
ENV PLAYWRIGHT_BROWSERS_PATH=/ms-playwright
RUN /app/.venv/bin/playwright install --with-deps --only-shell chromium \
    && apt-get install -y --no-install-recommends fonts-noto-core fonts-noto-cjk ffmpeg \
    && rm -rf /var/lib/apt/lists/*

ENV PATH="/app/.venv/bin:$PATH" \
    ATHENA_PROMPTS_DIR=/app/prompts \
    ATHENA_MODELS_CONFIG=/app/config/models.yaml \
    ATHENA_LAYOUTS_DIR=/app/layouts/base
RUN useradd --create-home --uid 10001 athena && chown -R athena /app
USER athena

EXPOSE 8080
CMD ["scripts/start_backend.sh"]
