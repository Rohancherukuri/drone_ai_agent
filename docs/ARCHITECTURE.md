# Architecture

## What it is for

A property owner cannot watch hours of drone footage. This agent does, and gives them three things: an alert within the frame where something goes wrong, a log they can trust, and answers to questions about what happened.

Key requirements:

1. **Alert immediately and explainably.** Every alert states the rule, the measurement and the frames behind it.
2. **Remember across the whole day.** A truck that comes back is recognised as the same truck.
3. **Make every frame findable** by time, object, colour, place or a plain description.

## The system

```mermaid
flowchart LR
  subgraph Sources
    S[Simulated patrols]
    V[Video + telemetry CSV]
    L[Live frames]
  end
  UI[React app<br/>OpenUI dashboards] <-->|HTTP, WebSocket| API[FastAPI]
  S & V & L --> API
  API -->|job| R[(Redis<br/>queue, live updates, cache)]
  R --> W[Workers<br/>LangGraph]
  R -->|live updates| API
  W --> P[Mirage<br/>every frame]
  W --> Q[Qwen 3.5<br/>vision + language]
  API --> Q
  W --> DB[(SurrealDB<br/>frames, log, alerts, objects)]
  API --> DB
  W --> M[(Frame images)]
  API --> M
```

A worker takes one mission at a time and handles its frames in order, because tracking depends on order. Different missions run in parallel on different workers.

### One frame

```mermaid
flowchart LR
  look -->|nothing new| track[locate and track]
  look -->|something new, scene changed,<br/>or 10 s since last| careful[careful look]
  careful --> track --> remember --> judge --> record
  judge -.->|alert is sent now| UI((Screen))
  judge -.->|afterwards| crew[CAMEL review crew]
```

| Step | What happens |
|---|---|
| look | Text goes to the text reader. Pixels go to Mirage. |
| careful look | The larger vision model checks only the frames worth its time. |
| locate and track | JAX casts each box to the ground using the drone's position, height and camera angle, then matches it to known tracks. |
| remember | Vehicles are linked between visits by colour and make. |
| judge | Rules in `config/rules.yaml` are checked. |
| record | The frame, log entries, alerts and object links are written to SurrealDB. |

## Decisions

**Alerts come from rules, never from a language model.** They fire in milliseconds, give the same answer every time, and work with every model offline. A three-agent CAMEL crew (analyst, sceptic, dispatcher) reviews each alert after it is sent. It adds an opinion and advice; it cannot delay an alert or change its severity, and it cannot call a critical alert harmless.

**Track on the ground, not in the picture.** The drone moves, so a parked car moves across the image. Projecting to metres fixes that, and gives zones and distances for free. Without telemetry the tracker falls back to image positions and zones are unknown.

**Two sizes of vision model.** Mirage is small enough to run on every frame. The larger model is slow, so a router calls it when something changes.

**People are not linked between visits.** Clothing is weak evidence, and a wrong link is a false accusation. Two people in the same jacket stay two people.

**Model text is checked before anyone sees it.** Any number in a summary, answer or review that was not in the facts supplied causes the text to be thrown away and replaced by one built from the index. This catches invented times and counts. It does not catch every kind of mistake.

**Generated dashboards cannot show made-up figures.** The model writes only the layout, in OpenUI Lang. Numbers arrive through read-only queries when the page renders.

**Everything degrades instead of failing.** With no language model, the summary comes from a template, answers from the index, and advice from the rule's playbook. With no vision model, uploads get movement detection and say that objects are not identified.

## Technology

| Part | Choice | Why |
|---|---|---|
| Python projects | [uv](https://docs.astral.sh/uv/) | One lock file gives the same packages on a laptop, in CI and in the images. |
| Quick vision | [Mirage](https://cactuscompute.com/blog/mirage), 51M parameters, 22 MB, Apache 2.0 | Boxes, attributes and text in one pass on a CPU. Its makers publish no detection benchmarks, so measure it on your own footage. |
| Careful vision and language | Qwen 3.5 9B by default, Apache 2.0 | One model covers images, tool calling and text, so it is loaded once. 4B for 8 GB machines; Qwen 3.8 27B for a 24 GB GPU. |
| Embeddings | BGE-small-en-v1.5, MIT | Small and runs on CPU. A no-download fallback is built in. |
| Frame graph | LangGraph | The careful-look branch is a real decision, and each step is traceable. |
| Review crew | CAMEL | Role-based agents that argue with each other. |
| Assistant | LangChain | Tool calling over the index, limited to one mission. |
| Very large models | AirLLM, optional, reviews only | See below. |
| Tracing | LangSmith, off by default | Useful for debugging agents. It is hosted and not open source. |
| Numerics | JAX | Batched geometry and Kalman filters. For one drone NumPy would do; these kernels extend to many drones on a GPU. |
| Database | SurrealDB | Time filters, full-text search, vector search and object-to-frame links in one place. |
| Logs | structlog, one shared folder | Structured lines from every service, readable together without running a log server. |
| Queue and cache | Redis streams and pub/sub | Work survives a worker crash, and live updates reach every API process. |
| Dashboards | [OpenUI Lang](https://www.openui.com/dashboards), MIT packages | OpenUI's hosted Dashboards product needs their cloud key. This uses their open renderer with our own components instead. |

### Why AirLLM is optional

AirLLM runs a model larger than the GPU by keeping it on disk and loading one layer at a time. Memory use is tiny, but every token re-reads the whole model. In a test here, a toy model with three layers took about a second per token on a CPU. A frame arrives every few seconds and a person waits for each answer, so it cannot serve either.

Alert reviews are different: the alert has already been sent, so a review can take minutes. `services/airllm` puts AirLLM behind the same kind of API as Ollama, and `REVIEW_BASE_URL` points only the review crew at it. It is a separate uv project because it needs PyTorch and Transformers, which the analyst does not. The default Qwen 3.5 9B fits in ordinary memory and does not need it.

## The interface

The footage is the interface, so everything around it is neutral and colour is used only for data: severity, or the kind of object. Severity always has a shape as well as a colour.

One idea links the panels. Choosing an object or a place anywhere applies everywhere: the timeline shows when that object appeared, the map shows where it went, the picture magnifies it, and the lists filter. A dashboard is a way in to the footage and not an end point, so its bars and rows open the frames behind them.

## The frame index

Each frame is a row with its time, caption, labels, colours, zones, position and a 384-number vector. A free-text search runs BM25 word search and vector search together and merges the rankings, with time, object, colour and place as exact filters. `entity -> seen_in -> frame` links answer "every frame with this truck".

## Logs

Every service writes to one folder, and one reader merges them. Our own services use `ServiceLogs`, a small class over structlog that writes a JSON line to a file and a readable one to the console. nginx is configured to write the same shape. Redis, SurrealDB and Ollama keep their own formats, which the reader recognises.

Two ids tie the lines together. `mission` is on everything written while a mission is analysed, in whichever process. `request` is created by nginx, passed to the API and logged by both.

Redis and nginx write local times without saying whose, and a container's clock is usually on UTC while the computer reading the files is not. The reader works out the difference from each file's modification time.

A log server such as Grafana Loki would add long-term storage and charts. It was left out because it means three more containers for a system that runs on one computer. The files are JSON lines, so a collector can be pointed at the folder later without changing any code.

## Scaling

| Grows | Response |
|---|---|
| More drones | Add workers. Each mission is independent. |
| A worker dies | Another claims its job after a minute and starts that mission again. Record ids are fixed, so nothing is duplicated. |
| More vision work | Serve the model with vLLM on a GPU by changing `LLM_BASE_URL`, and raise `VLM_INTERVAL_S`. |
| More frames | Skip near-identical frames using the stored `change` score. Move images from the shared volume to object storage. |
| More history | Partition by site and month, and delete images on a schedule while keeping the log. |

Known limits: a live feed occupies a worker until it ends; a restarted mission begins again from its first frame; and model reviews run one at a time, so a slow review model holds its worker after the footage is finished.

Before real use this also needs user accounts with per-site permissions (there is only one shared key), HTTPS in front, a retention policy for footage of people, and alerts delivered to a phone.

## Testing

67 automated tests run the real API, LangGraph and SurrealDB. They cover:

- the assignment's examples: truck logged at the garage at 12:00, loitering alert at 00:01, second entry recognised
- a full simulated day that must raise exactly ten expected alerts, and a quiet morning that must raise none
- alert limits: one frame too early, by day instead of night, across midnight, only once per person
- geometry checked against its inverse, and zones checked against the simulator's true positions
- live frames, video upload, WebSocket updates, refused input, and a mission taken over from a dead worker
- logs: every service's format, time zones, rotation, hidden secrets, and following a mission or request
- wiring to the models, using a stand-in server that speaks the same protocol

`uv run mypy` and `uv run ruff check` also require type hints and docstrings on the backend code. The AirLLM service has its own test, which runs real AirLLM on a tiny random model.

Measured on a 2-core cloud machine without a GPU, for text frames: 13 ms per frame (median) including tracking, rules and storage, and 14 ms per hybrid search.

### Not yet tested

These need downloads that were blocked where this was built:

- **Real model quality.** Mirage, Qwen and BGE have not been run. The stand-in server proves the requests and parsing, not the answers.
- **AirLLM with a real model.** Only the tiny random model was run, on a CPU.
- **The Docker images.** The Compose files validate, but the images have not been built. Their uv steps were run by hand outside Docker.
- **A separate SurrealDB server.** Tests use the same database engine embedded in the process.
- **Real drone footage.** Simulated frames carry text descriptions, as the assignment allows, so the simulated results say nothing about vision accuracy.

## What was tried

| Tried | Found | Now |
|---|---|---|
| ORB features to cancel camera motion | 1,530 false detections over four test flights, because grass matched badly | SIFT: 8 false, and 200 of 204 real movements found |
| CAMEL's default token counter | Downloads OpenAI's tokenizer, so the "local" crew failed offline | A small local counter |
| CAMEL 0.2.90 with the newest `mcp` | Import error | `mcp<2` is pinned |
| Waiting for work with the Redis client's default limits | An idle worker crashed after five seconds. The tests always had work waiting, so only a manual run showed it | Shorter waits, a longer limit, and a test with an idle worker |
| Labels stored whole | "Show all truck events" missed the pickup truck | Labels are also stored word by word |
| Field descriptions in the JSON schema only | A server may enforce a schema without showing it to the model | The box format is written into the prompt |

## Next steps

1. Label about 200 real aerial frames and measure Mirage, Qwen and the two together: precision and recall for people and vehicles, by day and by night.
2. Read number plates, so that two identical trucks are told apart.
3. Learn what is normal for each hour and place, and flag what is not.
4. Let an alert ask the drone for a closer look, with a person approving.
