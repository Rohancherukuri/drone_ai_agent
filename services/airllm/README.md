# AirLLM server

Runs one model that is too big for your GPU, slowly. Optional: the drone analyst works without it.

**Use it when** you want a stronger model to review alerts than your GPU can hold, and can wait minutes for each review.

**Do not use it for** frames, questions or dashboards. AirLLM reads the whole model from disk for every token. A model that fits in memory is far faster with Ollama.

```powershell
cd services/airllm
uv sync
$env:AIRLLM_MODEL = "Qwen/Qwen3.8-27B"
uv run airllm-server                   # http://127.0.0.1:8100/v1
```

Then set `REVIEW_BASE_URL=http://host.docker.internal:8100/v1` for the analyst (`http://127.0.0.1:8100/v1` without Docker). On Windows, start the server with `$env:HOST = "0.0.0.0"` if containers need to reach it.

In Docker: `docker compose --profile airllm up --build`, with `REVIEW_BASE_URL=http://airllm:8100/v1` in `.env`.

| Variable | Default | |
|---|---|---|
| `AIRLLM_MODEL` | `Qwen/Qwen3.8-27B` | Hugging Face repository or local folder |
| `AIRLLM_COMPRESSION` | none | `4bit` or `8bit`, needs `bitsandbytes` and a GPU |
| `AIRLLM_MAX_TOKENS` | 300 | Longest reply |
| `AIRLLM_CONTEXT` | 4096 | Longest prompt plus reply |

On Windows, `uv sync` installs the CPU build of PyTorch. To use an NVIDIA GPU, run it in Docker with `docker-compose.gpu.yml`, or inside WSL.

You need an NVMe SSD, and free space for the model twice over: the download and the copy split into layers. AirLLM runs code shipped with a checkpoint, so only use publishers you trust.
