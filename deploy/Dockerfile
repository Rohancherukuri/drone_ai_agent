# One container with everything in it, for a public demo link. Build from the repository root:
#   docker build -f deploy/Dockerfile -t drone-analyst-demo . && docker run -p 7860:7860 drone-analyst-demo
FROM node:22-slim AS web
WORKDIR /web
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend .
RUN npm run build

FROM ghcr.io/astral-sh/uv:0.11-python3.12-bookworm-slim
WORKDIR /app
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_CACHE_DIR=/tmp/uv \
    HOME=/data/home MEDIA_DIR=/data/media CONFIG_DIR=/app/config STATIC_DIR=/app/web \
    SURREAL_URL=surrealkv:///data/db CACTUS_TELEMETRY=0 LOG_DIR=/data/logs HOST=0.0.0.0 PORT=7860
COPY backend/pyproject.toml backend/uv.lock backend/.python-version ./
RUN uv sync --frozen --no-dev --no-install-project --extra vision
COPY backend/src ./src
RUN uv sync --frozen --no-dev --no-editable --extra vision
COPY backend/config ./config
COPY --from=web /web/dist ./web
RUN useradd --uid 1000 --no-create-home app && mkdir -p /data/home /data/media && chown -R app /data
USER app
EXPOSE 7860
# One process only: the queue and the database both live inside it.
CMD ["uv", "run", "--no-sync", "sentinel-api"]
