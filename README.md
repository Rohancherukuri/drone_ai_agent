# Drone Security Analyst Agent

An AI agent that watches a property through a docked drone. It reads the drone's telemetry and video as they arrive, logs what it recognises, remembers it across the whole day, and raises an alert the moment something needs attention.

- **Log:** `Blue Ford F150 spotted at garage`, 12:00
- **Alert:** `Person loitering at main gate, 00:01.`
- **Question:** "How many times did the blue Ford F150 enter?" → "twice, at 08:05 and 15:20"

**Contents:** [Summary](#project-summary) · [Quick start](#quick-start) · [How it works](#how-it-works) · [Your own footage](#what-happens-with-your-own-footage) · [Agents](#ai-agent-architecture) · [Models](#models) · [Technology](#technology-stack) · [Folders](#folder-structure) · [Interface](#the-interface) · [Testing](#testing) · [Limits](#known-limits)

| Other documents | |
|---|---|
| [SETUP_AND_RUN.md](SETUP_AND_RUN.md) | Installing, models, running with or without Docker, logs, common problems |
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | Design decisions, scaling, what was tried |
| [project_folder_structure.md](project_folder_structure.md) | Every file and what it is for |
| [AGENTS.md](AGENTS.md) | The agents in detail, and rules for AI coding assistants working here |

## Project summary

**The problem.** A property owner cannot watch hours of drone footage, and a camera that only records helps after the event.

**What this does about it**

| Need | How it is met |
|---|---|
| Know at once when something is wrong | 14 rules are checked on every frame. Each alert says why it fired and what to do |
| Trust the alert | Alerts come from fixed rules, not from a language model, so the same footage always gives the same alerts |
| Remember the whole day | A returning vehicle is recognised, and its visits and entries are counted |
| Find any moment | Every frame is indexed by time, object, colour, place and meaning |
| Understand it quickly | A one-sentence summary, a line for each flight, and answers to follow-up questions |

**What you can try without any AI model:** a simulated day of 9 patrols (217 frames) with routine traffic, two break-in attempts and two safety incidents. It raises exactly ten alerts. A second, quiet scenario raises none.

## Quick start

You need [uv](https://docs.astral.sh/uv/) and Node.js 22.12 or newer. uv installs Python for you.

```powershell
# Terminal 1
cd backend
uv sync --extra vision --extra embeddings
uv run sentinel-api          # wait for "API ready"

# Terminal 2
cd frontend
npm install
npm run dev                  # open http://localhost:5173
```

Choose "A day at Hillside Works". To connect AI models, or to use Docker, follow [SETUP_AND_RUN.md](SETUP_AND_RUN.md).

Without Docker, settings are read from `backend/.env`. With Docker, they are read from `.env` in this folder.

## How it works

```mermaid
flowchart LR
  F[Frame + telemetry] --> L[1 Look]
  L -->|something changed| C[2 Careful look]
  L --> T
  C --> T[3 Locate and track]
  T --> M[4 Remember]
  M --> J[5 Judge]
  J --> R[6 Record]
  J -.->|alert, at once| U((Your screen))
  J -.->|afterwards| X[Review crew]
  R --> DB[(Frame index)]
  DB --> A[Assistant]
  DB --> S[Summary]
  DB --> D[Dashboards]
```

1. **Look.** A text description is read directly. A picture goes to Mirage, a very small vision model that is quick enough for every frame.
2. **Careful look.** The larger Qwen model sees a frame only when something new appears, the scene changes, or 10 seconds have passed.
3. **Locate and track.** The drone's position, height and camera angle turn each box in the picture into a point on the ground. Objects are then followed in metres, so a parked car stays parked while the drone moves.
4. **Remember.** Vehicles are linked between visits by colour and make. People are never linked, because clothing is weak evidence.
5. **Judge.** The rules in `backend/config/rules.yaml` are checked and alerts go out immediately.
6. **Record.** The frame, log entries, alerts and objects are saved and indexed in SurrealDB.

After an alert is sent, three agents review it and add advice. When the footage ends, the summary is written.

## What happens with your own footage

### Uploading a recorded video

Choose **New footage**, drop in the video, and optionally add a telemetry file and the time it was recorded.

1. The file is checked. It can be up to 200 MB, and the first 10 minutes are analysed.
2. One frame a second is taken from it.
3. Each frame goes through the six steps above, and results appear as they are found.
4. When it ends you get the summary, and you can search it and ask questions, as with the simulated day.

**What you get depends on which models are running**

| Running | What you get |
|---|---|
| Mirage and Qwen | Objects, colours, activity, log, alerts, written summary and answers |
| Mirage only | Objects, log and alerts. Summary and answers come from templates and the index |
| Neither | **Movement only.** Boxes around things that moved, with no names and no alerts about people or vehicles. The summary says so plainly |

Run `uv run sentinel-check` in `backend` first: it shows which models work.

**What you get also depends on telemetry**

| | With a telemetry file | Without one |
|---|---|---|
| Position on the map, paths, zones | Yes | No |
| Person down, climbing, fire or smoke, crowd | Yes | Yes |
| Unattended item | Yes | Roughly, because distance is guessed from the picture |
| Loitering, restricted area, gate blocked, vehicle after hours, repeat entry | Yes | **No**, these depend on knowing the place |
| Battery, link and boundary alerts | Yes | No |
| Same vehicle recognised again | Yes | Yes |

The telemetry file is a CSV with a `t` column (seconds from the start of the video) and either `x,y` in metres or `lat,lon`. `alt_m`, `heading_deg`, `pitch_deg`, `battery_pct` and `link_pct` are optional but make positions accurate:

```csv
t,lat,lon,alt_m,heading_deg,pitch_deg,battery_pct
0,18.55909,73.77724,28,0,-72,97
1,18.55910,73.77724,28,0,-72,97
```

**Two things to set for your own property**

- **The site plan.** `backend/config/site.yaml` describes a made-up property. Until you replace its position, size, time zone and zones with yours, places in your footage will be wrong or missing.
- **The recording time.** Night rules use it. If you leave it empty, the time of upload is used.

### A live camera

There is no built-in connection to a drone or an RTSP camera. Frames are sent to the API, and results show in the app as they arrive. This script sends one frame a second from a webcam (`0`) or a network camera (an `rtsp://` address). For a recorded file, use the upload instead.

```python
# Save as backend/push_live.py, then run: uv run python push_live.py 0
import base64
import sys
import time
from datetime import UTC, datetime

import cv2
import httpx

source = int(sys.argv[1]) if sys.argv[1].isdigit() else sys.argv[1]
api = httpx.Client(base_url="http://127.0.0.1:8000/api/missions", timeout=30)
mission = api.post("/live", json={"name": "My camera"}).raise_for_status().json()["id"]
print(f"Watch it at http://localhost:5173/#{mission}. Ctrl+C to stop.")
camera, due = cv2.VideoCapture(source), 0.0
try:
    while True:
        ok, frame = camera.read()  # read every frame, so old ones do not queue up
        if not ok:
            break
        if time.monotonic() >= due:
            due = time.monotonic() + 1
            jpeg = cv2.imencode(".jpg", frame)[1].tobytes()
            body = {"ts": datetime.now(UTC).isoformat(), "image": base64.b64encode(jpeg).decode()}
            api.post(f"/{mission}/frames", json=body).raise_for_status()
except KeyboardInterrupt:
    pass
finally:
    api.post(f"/{mission}/finish")
```

A frame may also carry `telemetry`. A feed that goes quiet for 5 minutes is ended. If the models need more than a second per frame, results fall behind the camera.

## AI agent architecture

Five agents and one rule engine, each with one job. [AGENTS.md](AGENTS.md) describes them in detail.

| Agent | Type | Built with | Role |
|---|---|---|---|
| **Frame analyst** | Workflow agent: a graph of steps with a decision in it | LangGraph | Runs on every frame. Decides whether a frame deserves the larger model |
| **Review crew** | Multi-agent: analyst, sceptic, dispatcher | CAMEL | Debates each alert after it is sent, then writes a verdict and advice |
| **Assistant** | Tool-calling agent with memory of the conversation | LangChain | Answers questions by searching the frame index |
| **Summary writer** | Single model call, fact-checked | LangChain | Writes the one-sentence summary |
| **Dashboard writer** | Generates interface code | LangChain, OpenUI Lang | Turns a request into a dashboard layout. The numbers come from the database |
| *Rule engine* | *Not AI, on purpose* | Python, YAML | Raises every alert |

**Safeguards**

- No agent can create, delay, delete or change the severity of an alert.
- Any number in a model's text that is not in the facts it was given causes the text to be replaced by one built from the index.
- Text inside a picture or a log is treated as evidence, never as an instruction.
- If a model is missing or fails, that part falls back to something simpler and says so.

## Models

| Model | Job | Runs on | Licence |
|---|---|---|---|
| Mirage (`Cactus-Compute/mirage`) | Quick look at every frame | This computer, on the CPU | Apache 2.0 |
| Qwen 3.5 9B (`qwen3.5:9b`) | Careful look, reviews, answers, summary, dashboards | Ollama, or any OpenAI-compatible server | Apache 2.0 |
| BGE-small-en-v1.5 | Search by meaning | This computer, on the CPU | MIT |
| Qwen 3.8 27B | Optional: slower, stronger alert reviews | AirLLM, see [services/airllm](services/airllm/README.md) | Apache 2.0 |

All are free and open. Smaller and larger choices, and how to download them, are in [SETUP_AND_RUN.md](SETUP_AND_RUN.md#2-get-the-models).

## Technology stack

**Python (backend)**

| Purpose | Used |
|---|---|
| API and live updates | FastAPI, Uvicorn, WebSockets |
| Agents | LangGraph, LangChain, CAMEL-AI; LangSmith for optional tracing |
| Video and vision | OpenCV, Mirage (`cactus-compute`) |
| Position, tracking | JAX, NumPy, SciPy |
| Data types and settings | Pydantic |
| Logs | structlog |
| Quality | pytest, Ruff, mypy |
| Packages and commands | uv |

**TypeScript (frontend)**

| Purpose | Used |
|---|---|
| Interface | React 19 |
| Generated dashboards | OpenUI (`@openuidev/react-lang`), Zod |
| Build and development server | Vite |

Charts, the map and the timeline are written for this project in SVG and CSS, with no chart or component library.

**Data and hosting**

| Purpose | Used |
|---|---|
| Frame index, log, alerts, objects | SurrealDB: time filters, text search, vector search and links in one database |
| Queue, live updates, cache | Redis. Not needed when everything runs in one process |
| Containers | Docker Compose, nginx |

## Folder structure

```text
drone_ai_agent/
├── backend/                  the Python analyst
│   ├── config/               site plan, alert rules, scenarios. Edit these for another property
│   ├── src/sentinel/
│   │   ├── agents/           every agent, and the connection to the models
│   │   ├── api/              HTTP and WebSocket routes
│   │   ├── core/             settings and sentence vectors
│   │   ├── domain/           types shared by everything
│   │   ├── ingestion/        simulator, video files, telemetry CSV
│   │   ├── kernels/          JAX geometry and Kalman filter
│   │   ├── logs/             writes and reads the logs of every service
│   │   ├── perception/       Mirage, Qwen, text, movement, and the choice between them
│   │   ├── rules/            the alert engine
│   │   ├── services/         wiring, and the mission runner
│   │   ├── storage/          SurrealDB and Redis
│   │   └── tracking/         following and remembering objects
│   └── tests/
├── frontend/                 the React interface
│   └── src/
│       ├── components/       the screens
│       ├── lib/              data loading, playback, shared selection
│       ├── openui/           what a generated dashboard may use
│       └── styles/
├── services/airllm/          optional server for one very large model
├── deploy/                   single-container image for a demo link
├── docs/                     architecture
└── docker-compose.yml        the full system
```

Every file is described in [project_folder_structure.md](project_folder_structure.md).

## The interface

| Page | What it is for |
|---|---|
| **Watch** | Video with outlined objects, a map, and a timeline of who was in view when. The side panel holds the briefing, alerts, log, objects and questions |
| **Search** | Find frames by description, object, colour, place or time |
| **Dashboards** | Five ready-made ones, or describe your own when a model is connected |
| **Logs** | What every service is doing, for finding problems |

Everything is linked. Click an object anywhere and it is followed in the picture, on the map and along the timeline. Click a bar or a row in a dashboard to open the footage behind it. Press ? for keyboard shortcuts.

## Testing

```powershell
cd backend
uv run pytest                          # 67 tests, 3 are skipped without redis-server
uv run ruff check src tests            # style, docstrings, type hints present
uv run mypy                            # types
```

They cover the examples in the brief, a full day that must raise exactly ten alerts, a quiet morning that must raise none, limits one step either side, positions checked against the simulator's truth, uploads, live feeds, and failures of the models and of Redis.

## Known limits

- **The real models have not been measured.** The connections to them are tested with a stand-in server. Simulated frames carry text descriptions, so results on them say nothing about vision accuracy.
- **Not tested on real drone footage.** Mirage and Qwen are general models. People seen from above are only a few pixels tall, so expect misses.
- **The Docker images have not been built yet.**
- Two identical vehicles count as one, because number plates are not read.
- There is one shared access key and no user accounts.

## Privacy

Everything runs on your own computer by default. Two settings change that: a hosted model server in `LLM_BASE_URL` receives pictures and descriptions of your footage, and `LANGSMITH_TRACING` sends prompts and descriptions to LangSmith.
