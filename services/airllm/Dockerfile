FROM ghcr.io/astral-sh/uv:0.11-python3.12-bookworm-slim
WORKDIR /app
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_CACHE_DIR=/tmp/uv HF_HOME=/models HOME=/models HOST=0.0.0.0 LOG_DIR=/logs
# Dependencies first, so editing the code does not download PyTorch again.
COPY pyproject.toml uv.lock README.md .python-version ./
RUN uv sync --frozen --no-dev --no-install-project
COPY src ./src
RUN uv sync --frozen --no-dev --no-editable && useradd --uid 10001 --no-create-home app && mkdir -p /models /logs && chown app /models /logs
USER app
VOLUME /models
EXPOSE 8100
CMD ["uv", "run", "--no-sync", "airllm-server"]
