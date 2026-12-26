# uv installs Python packages from uv.lock, so every build gets the same versions.
FROM ghcr.io/astral-sh/uv:0.11-python3.12-bookworm-slim AS base
WORKDIR /app
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_CACHE_DIR=/tmp/uv \
    HOME=/data/home MEDIA_DIR=/data/media CONFIG_DIR=/app/config HOST=0.0.0.0 PORT=8000 CACTUS_TELEMETRY=0 \
    LOG_DIR=/logs FASTEMBED_CACHE_PATH=/data/home/fastembed
COPY pyproject.toml uv.lock .python-version ./
# Dependencies only, so this slow layer is reused until the lock file changes.
RUN uv sync --frozen --no-dev --no-install-project --extra vision --extra embeddings
COPY config ./config
COPY src ./src

# `docker compose run --rm tests`
FROM base AS tests
RUN uv sync --frozen --extra vision --extra embeddings
COPY tests ./tests
CMD ["uv", "run", "--no-sync", "pytest", "-q", "-p", "no:cacheprovider"]

FROM base AS runtime
RUN uv sync --frozen --no-dev --no-editable --extra vision --extra embeddings \
    && useradd --uid 10001 --no-create-home app && mkdir -p /data/home /data/media /logs && chown -R app /data /logs
USER app
# /data holds frame images and downloaded model weights.
VOLUME /data
EXPOSE 8000
CMD ["uv", "run", "--no-sync", "sentinel-api"]
