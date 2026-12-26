FROM python:3.12-slim-bookworm
RUN pip install --no-cache-dir uv==0.11.32
WORKDIR /app
ENV UV_PYTHON_DOWNLOADS=never UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_CACHE_DIR=/tmp/uv HF_HOME=/models HOME=/models HOST=0.0.0.0 LOG_DIR=/logs
# Dependencies first, so editing the code does not download PyTorch again.
COPY pyproject.toml uv.lock README.md .python-version ./
# The cache is removed in each step: it belongs to root, and uv refuses to start for the app user if it cannot open it.
RUN uv sync --frozen --no-dev --no-install-project && rm -rf /tmp/uv
COPY src ./src
RUN uv sync --frozen --no-dev --no-editable && rm -rf /tmp/uv && useradd --uid 10001 --no-create-home app && mkdir -p /models /logs && chown app /models /logs
USER app
VOLUME /models
EXPOSE 8100
CMD ["uv", "run", "--no-sync", "airllm-server"]
