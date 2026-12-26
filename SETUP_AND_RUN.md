# Set up and run

From an empty computer to a running system, with every model it uses. Commands are for Windows PowerShell; where macOS or Linux differs, it says so.

- [1. Pick a way to run it](#1-pick-a-way-to-run-it)
- [2. Get the models](#2-get-the-models)
- [3. Run everything with Docker](#3-run-everything-with-docker)
- [4. Run without Docker](#4-run-without-docker)
- [5. The running system](#5-the-running-system)
- [6. Logs](#6-logs)
- [7. Everyday commands](#7-everyday-commands)
- [8. If something goes wrong](#8-if-something-goes-wrong)
- [9. What has not been tested](#9-what-has-not-been-tested)

## 1. Pick a way to run it

| | Docker | Without Docker |
|---|---|---|
| Good for | Running the complete system | Changing the code |
| You install | Docker Desktop | uv and Node.js 22 |
| What runs | Every service in its own container | One Python process with the database and queue inside it, plus the web interface |
| Keeps data after a restart | Yes | Only if you set `SURREAL_URL` (section 4) |

Either way, you can try it before downloading any model: the simulated day needs none. Models are needed to analyse real video, and for written answers, summaries and alert reviews.

### Install what you need

| Tool | Needed for | Windows | Check it |
|---|---|---|---|
| [Docker Desktop](https://docs.docker.com/desktop/) | Docker | Download, install, start it | `docker compose version` |
| [uv](https://docs.astral.sh/uv/) | Without Docker | `winget install --id=astral-sh.uv -e` | `uv --version` |
| [Node.js 22](https://nodejs.org) | Without Docker | Download the LTS installer | `node --version` |
| [Ollama](https://ollama.com/download) | Language and vision models | Download and install | `ollama --version` |

You do not need to install Python. uv downloads the right version.

On macOS or Linux, install uv with `curl -LsSf https://astral.sh/uv/install.sh | sh`.

## 2. Get the models

| Model | Job | Size | Where from | How it arrives |
|---|---|---|---|---|
| Qwen 3.5 | Careful look at frames, answers, summaries, reviews, dashboards | 3 to 8 GB | Ollama | You pull it |
| Mirage | Quick look at every video frame | 22 MB, plus its engine | Hugging Face, `Cactus-Compute/mirage` | By itself, on first use |
| BGE-small-en-v1.5 | Search by meaning | 67 MB | Hugging Face, `Qdrant/bge-small-en-v1.5-onnx-Q` | By itself, on first use |
| Qwen 3.8 27B | Optional: slow, stronger alert reviews | About 56 GB | Hugging Face | Only if you turn on AirLLM |

### Qwen, with Ollama

Choose by the memory you have. The same model does both jobs, `LLM_MODEL` (text) and `VLM_MODEL` (pictures), so it is loaded once.

| Your computer | Model | Download |
|---|---|---|
| 8 GB of memory | `qwen3.5:4b` | 3 to 4 GB |
| 16 GB of memory, or an 8 GB graphics card | `qwen3.5:9b` (the default) | About 7 GB |
| 24 GB graphics card | `qwen3.8:27b` | About 19 GB |

```powershell
ollama pull qwen3.5:9b
ollama run qwen3.5:9b "Say hello"     # a first test
ollama ps                             # shows whether it runs on the GPU or the CPU
```

**Give Ollama more room for long prompts.** Its usual limit is 4,096 tokens, and a picture with instructions, or the dashboard prompt, can pass that. Ollama then cuts off the start without an error.

```powershell
setx OLLAMA_CONTEXT_LENGTH 16384
```

Then quit Ollama from the taskbar and start it again. This uses more memory; if the model no longer fits, try 8192. In Docker this is already set.

To keep models on another drive, set `OLLAMA_MODELS` the same way, for example `setx OLLAMA_MODELS D:\ollama`.

### Any other model from Hugging Face, through Ollama

Ollama can pull GGUF files straight from Hugging Face:

```powershell
ollama pull hf.co/<user>/<repository>:<quantization>
# for example
ollama pull hf.co/bartowski/Llama-3.2-3B-Instruct-GGUF:Q4_K_M
```

Then put the full name, `hf.co/...`, in `LLM_MODEL`. Two things to check on the model's page first:

- `LLM_MODEL` must support **tools**. Without that, questions are answered from the index instead.
- `VLM_MODEL` must accept **images**. Many GGUF files hold only the text half of a vision model.

### Mirage and the search model, from Hugging Face

They download the first time they are used. To fetch them now and test them, run the check in section 3 or 4.

They need no account. If you hit a download limit, create a token at https://huggingface.co/settings/tokens and set it as `HF_TOKEN`.

**For a computer with no internet,** let them download on one that has it, then copy these folders across:

| Model | Folder |
|---|---|
| Mirage | `%USERPROFILE%\.cache\huggingface` |
| Search model | `%USERPROFILE%\.cache\fastembed` |
| Ollama models | `%USERPROFILE%\.ollama\models` |

### Optional: a very large model with AirLLM

AirLLM runs a model that is too big for your graphics card by reading it from disk piece by piece. It takes minutes per reply, so it is used only for alert reviews, which are written after the alert is sent. Skip this unless you want it.

```powershell
cd services/airllm
uv sync
uv run hf download Qwen/Qwen3.8-27B    # about 56 GB, and the same again when it is first split
```

Start it as described in [services/airllm/README.md](services/airllm/README.md), then set `REVIEW_BASE_URL`.

### Optional: someone else's server

Any server that speaks the OpenAI format works, such as vLLM or a hosted provider of open models. Set `LLM_BASE_URL`, `LLM_API_KEY`, `LLM_MODEL` and `VLM_MODEL`. Pictures and descriptions of your footage then leave your computer. If it rejects requests, set `LLM_EXTRA_BODY={}`.

## 3. Run everything with Docker

**1. Make your settings file,** in the project folder:

```powershell
copy .env.example .env
notepad .env
```

Set `SURREAL_PASS` to any long random value. Check that `LLM_MODEL` and `VLM_MODEL` name the model you pulled.

**2. Choose where Ollama runs.**

| Ollama is | In `.env` | Start with |
|---|---|---|
| Installed on this computer (best on Windows) | `LLM_BASE_URL=http://host.docker.internal:11434/v1` | `docker compose up --build -d` |
| In a container | `LLM_BASE_URL=http://ollama:11434/v1` | `docker compose --profile models up --build -d` |
| In a container, with an NVIDIA card | the same | `docker compose -f docker-compose.yml -f docker-compose.gpu.yml --profile models up --build -d` |
| Not used | `LLM_BASE_URL=` | `docker compose up --build -d` |

With Ollama in a container, the models in `.env` are pulled for you. On Linux with Ollama installed on the computer, also set `OLLAMA_HOST=0.0.0.0:11434` for it so containers can connect, and block that port in your firewall.

**3. Start it** with the command from the table. The first build downloads a few gigabytes.

**4. Check it.** This downloads Mirage and the search model, then shows each model a drawn picture of a blue pickup at a gate:

```powershell
docker compose exec api uv run --no-sync sentinel-check
```

Each line says `OK`, `skipped` (switched off in your settings) or `FAILED` with what to do. A working setup looks like this:

```text
Log folder      OK       /logs (0.0 s)
Database        OK       ws://surrealdb:8000/rpc (0.1 s)
Queue           OK       redis://redis:6379/0 (0.0 s)
Search model    OK       bge-small-en-v1.5 (6.2 s)
Mirage          OK       shown a blue pickup at a gate, it saw: ...
Language model  OK       qwen3.5:9b replied: 'ready' (9.8 s)
Vision model    OK       shown a blue pickup at a gate, it saw: ...
Review model    skipped  REVIEW_BASE_URL is empty, so reviews use the main model
```

`OK` means the model answered. Whether it saw the right thing is for you to judge.

**5. Open http://localhost:8080** and choose "A day at Hillside Works", or upload a video.

## 4. Run without Docker

**1. Start the analyst.**

```powershell
cd backend
uv sync --extra vision --extra embeddings
```

To use the models and keep data between runs, create `backend/.env`:

```ini
LLM_BASE_URL=http://127.0.0.1:11434/v1
LLM_MODEL=qwen3.5:9b
VLM_MODEL=qwen3.5:9b
EMBEDDER=fastembed
SURREAL_URL=surrealkv://var/db
```

```powershell
uv run sentinel-check       # downloads the small models and tests everything
uv run sentinel-api         # http://localhost:8000
```

**2. Start the interface,** in a second terminal:

```powershell
cd frontend
npm install
npm run dev                 # open http://localhost:5173
```

Add `RELOAD=true` to `backend/.env` to restart the analyst whenever you save a file.

If you change `EMBEDDER` later, analyse old footage again: the two kinds of search cannot be mixed.

## 5. The running system

```mermaid
flowchart TB
  B[Browser<br/>localhost:8080]
  subgraph docker[Docker network]
    W[web<br/>nginx :8080]
    A[api<br/>FastAPI :8000]
    K[worker<br/>LangGraph, Mirage, JAX]
    R[(redis<br/>:6379)]
    S[(surrealdb<br/>:8000)]
    D[(data volume<br/>images, small models)]
    G[log-keeper]
  end
  O[Ollama :11434<br/>on this computer or in a container]
  X[airllm :8100<br/>optional]
  L[[logs folder<br/>on your computer]]

  B -->|pages, API, live updates| W --> A
  A -->|queue a mission| R -->|take a mission| K
  K -->|frames, alerts as they happen| R -->|live updates| A
  A & K --> S
  A & K --> D
  K -->|careful look, summary, reviews| O
  A -->|questions, dashboards| O
  K -.->|reviews, if set| X
  docker -.->|every service writes| L
  G -.->|trims old logs| L
```

Only `web` can be reached from outside. The database, the queue and the API are private to Docker.

| Service | What it does | Port | Log file |
|---|---|---|---|
| `web` | Serves the interface, passes `/api` on | **8080**, open | `web.jsonl`, `web-error.log` |
| `api` | Missions, search, questions, dashboards | 8000 | `api.jsonl` |
| `worker` | Analyses footage frame by frame | none | `worker-<id>.jsonl` |
| `surrealdb` | Frames, log, alerts, objects | 8000 | `surrealdb.log.<date>` |
| `redis` | Queue, live updates, short-term cache | 6379 | `redis.log` |
| `log-keeper` | Trims and deletes old log files | none | none |
| `ollama` | Language and vision models, `--profile models` | 11434 | `ollama.log` |
| `airllm` | Very large model for reviews, `--profile airllm` | 8100 | `airllm.jsonl` |

**Start-up order.** `log-keeper`, then `redis` and `surrealdb`, then `api`, then `worker` and `web`. The API reports ready once it has reached the database and prepared its calculations; the first start can take a minute.

**What happens to a video**

1. The browser uploads it through `web` to `api`, which checks it, stores it on the data volume and puts a job in Redis.
2. A `worker` takes the job and reads the video, one frame a second by default.
3. Mirage looks at every frame. When something changes, the worker also asks Ollama for a careful look.
4. JAX works out where each object is on the ground, tracking follows it, and the rules are checked.
5. The frame, log entries and alerts are saved to SurrealDB and sent through Redis to `api`, and from there to your browser. Alerts appear at this point.
6. Three agents review each alert through Ollama. Their advice is added when it is ready.
7. At the end, the worker writes the one-sentence summary.

**Without Docker,** the `api` process does the worker's job too, with SurrealDB and the queue inside it.

**See that it is all up**

```powershell
docker compose ps
curl.exe http://localhost:8080/api/ready
```

The second shows whether the database and queue answer and which language model is connected. The API's own documentation is at http://localhost:8080/api/docs.

## 6. Logs

Every service writes to one folder: `logs/` in the project with Docker, `backend/var/logs/` without. There are three ways to read them, all merged into one timeline.

**In the app.** Open the Logs page. Filter by service, level or text, or show only the current footage. Click a line for its details, and "Follow this request" to trace one request from the web server into the API. If `API_KEY` is set, the page asks for it.

**In a terminal.**

```powershell
# with Docker
docker compose exec api uv run --no-sync sentinel-logs --follow
# without Docker, or for the same files from your computer
cd backend
uv run sentinel-logs --follow
uv run sentinel-logs --folder ../logs --follow
```

| To see | Add |
|---|---|
| Only some services | `worker redis` |
| Only problems | `--level warning` |
| The last quarter of an hour | `--since 15m` |
| One mission, whichever service handled it | `--mission <id>`, the part after `#` in the page's address |
| One web request | `--request <id>` |
| Lines that mention something | `--contains "Mirage"` |
| JSON for another tool | `--json` |

**As files.** Our own services and the web server write one JSON object per line:

```json
{"event": "Alert raised", "rule": "fence_climb", "severity": "critical", "frame": 44, "mission": "m88a3575d1b03", "service": "worker", "instance": "3f2a91c07be4", "level": "info", "ts": "2026-12-25T13:06:24.118Z"}
```

**What is logged:** each start and stop, mission, alert, review, model call with its time and token count, web request, reconnection and failure, and errors in the browser. **What is not:** passwords and keys, which are blanked out, and the text of questions and prompts.

**Settings,** in `.env`:

| Setting | Default | |
|---|---|---|
| `LOG_LEVEL` | `INFO` | `DEBUG` adds a line for every frame, with its time |
| `LOG_FOLDER` | `./logs` | Where Docker puts the files |
| `LOG_KEEP_DAYS` | 14 | Older files are deleted |
| `OLLAMA_LOG_FOLDER` | empty | Adds Ollama's log when it runs on this computer. On Windows: `C:/Users/<you>/AppData/Local/Ollama` |

Without Docker, set `LOG_DIR` in place of `LOG_FOLDER`. Ollama's log is found by itself, and nothing deletes old files, though each service keeps at most 60 MB.

**In your own code:**

```python
from sentinel.logs import bound, get_logger, timed

log = get_logger(__name__)
with bound(mission=mission_id):                # added to every line inside
    log.info("Plate read", plate_length=9)
    with timed(log, "Plate model answered"):   # adds the duration, or logs the failure
        ...
```

## 7. Everyday commands

Run these in the project folder.

| To | Command |
|---|---|
| Start, stop | `docker compose up -d`, `docker compose down` |
| Apply a change to `.env` | `docker compose up -d` |
| Apply a change to the code | `docker compose up --build -d` |
| Analyse three missions at once | `docker compose up -d --scale worker=3` |
| Restart one service | `docker compose restart worker` |
| Run the tests | `docker compose run --rm tests`, or `uv run pytest` in `backend` |
| Change the model | `ollama pull <name>`, edit `.env`, `docker compose up -d` |
| Delete all footage and results | `docker compose down -v`. **This cannot be undone.** It also deletes models kept in Docker |

Edit `backend/config/` to change the property, rules or scenarios, then rebuild.

**Before putting it online,** set `API_KEY` and put HTTPS in front. `API_KEY` protects uploads, live feeds, deletion and logs, but anyone with the address can still watch footage and ask questions.

## 8. If something goes wrong

Start with the check in section 3 or 4, then `sentinel-logs --level warning`.

| What you see | Why, and what to do |
|---|---|
| `Copy .env.example to .env and set SURREAL_PASS` | Do that. It must not be empty |
| Login to SurrealDB fails after changing `SURREAL_PASS` | The database keeps its first password. Put the old one back, or delete everything with `docker compose down -v` |
| `Language model FAILED ConnectError` | Ollama is not running, or `LLM_BASE_URL` is wrong. Inside Docker use `host.docker.internal`, not `localhost` |
| `not downloaded: qwen3.5:9b` | `ollama pull qwen3.5:9b`, or correct the name in `.env` |
| Vision model fails or describes the wrong scene | Raise `OLLAMA_CONTEXT_LENGTH`, and check that the model accepts images |
| "Movement only: no vision model is available" | Neither Mirage nor the vision model works. The check says why |
| Mirage fails on Windows without Docker | Smart App Control may be blocking its engine, which is not signed. Use Docker |
| Answers say "without a language model" | The model could not be reached, or its answer contained a number that is not in the log and was thrown away. The log says which |
| It is very slow | `ollama ps` shows whether the model is on the CPU. Use a smaller one, or raise `VLM_INTERVAL_S` to look closely less often |
| Port 8080 is taken | Set `WEB_PORT=8090` in `.env` |
| The build cannot find a SurrealDB image | Set `SURREAL_IMAGE` in `.env` to a tag listed on [Docker Hub](https://hub.docker.com/r/surrealdb/surrealdb/tags) |
| Files in `logs/` are missing for one service | `docker compose logs <service>` shows what it printed before it could write |

## 9. What has not been tested

This was built where Docker images and model downloads were blocked. Tested: the application, the database engine, Redis, the web server's configuration, the log viewer, and the connections to models using a stand-in server. Not tested:

- building and starting the Docker images, including the SurrealDB and Ollama containers and their log settings
- the real Mirage, Qwen and BGE models
- real drone footage

The check in section 3 covers the first two. If a step fails, its message and the log are the place to start.
