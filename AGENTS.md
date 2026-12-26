# AGENTS.md

Part 1 describes the AI agents inside this project. Part 2 is for AI coding assistants, such as Claude Code, Codex or Cursor, that work on the code.

# Part 1: The agents in this project

```mermaid
flowchart TB
  FA[Frame analyst<br/>LangGraph] -->|tracks and memory| RE[Rule engine<br/>not AI]
  RE -->|alert| P((Person))
  RE -->|alert| RC
  FA -->|frames, log, objects| IX[(Frame index)]
  subgraph RC[Review crew, CAMEL]
    AN[Analyst] --> SK[Sceptic] --> DI[Dispatcher]
  end
  DI -->|verdict and advice| P
  IX --> AS[Assistant<br/>LangChain tools] --> P
  IX --> SU[Summary writer] --> P
  IX --> DW[Dashboard writer<br/>OpenUI Lang] --> P
```

## Frame analyst

| | |
|---|---|
| Role | Turns one frame into detections, tracks, log entries, alerts and an index row |
| Type | Workflow agent: a fixed graph with one decision |
| Code | `backend/src/sentinel/agents/frame_graph.py`, `perception/router.py` |
| Model | Mirage on every picture, Qwen (`VLM_MODEL`) on chosen ones |
| Steps | `look` → `careful_look`, if needed → `locate_and_track` → `remember` → `judge` → `record` |
| Its decision | Take a careful look when an object is new, the scene changed, or `VLM_INTERVAL_S` has passed |
| Memory | One instance per mission holds the tracker, the remembered objects and the rules that have fired |
| If a model fails | Tries the next one, and finally movement detection. After three failures in a row a model sits out the mission |

## Rule engine

| | |
|---|---|
| Role | Raises every alert |
| Type | **Not an AI agent.** The same input always gives the same alerts |
| Code | `backend/src/sentinel/rules/engine.py`, rules in `backend/config/rules.yaml` |
| Why | An alert must be immediate, explainable, and work with every model offline |

## Review crew

Three agents discuss each alert after it has been sent.

| Agent | Role |
|---|---|
| Analyst | Says what most likely happened, and which facts support it |
| Sceptic | Gives the best innocent explanation, and says what the evidence does not show |
| Dispatcher | Weighs both and writes a verdict, an assessment, one action and what is still unknown |

| | |
|---|---|
| Type | Multi-agent discussion, one round, in order |
| Code | `backend/src/sentinel/agents/review_crew.py` |
| Model | `LLM_MODEL`, or `REVIEW_MODEL` when `REVIEW_BASE_URL` is set |
| Sees | A case file: the alert, its rule, and log entries from 15 minutes either side or about the same object |
| Cannot | Change the severity, delay the alert, or call a critical alert harmless |
| If a model fails | The rule's own advice is used |

## Assistant

| | |
|---|---|
| Role | Answers questions such as "What objects were in the video?" |
| Type | Tool-calling agent |
| Code | `backend/src/sentinel/agents/assistant.py`; without a model, `questions.py` |
| Tools | `search_frames`, `list_objects`, `list_alerts`, `read_log`. All read-only and limited to one mission |
| Memory | The last four questions and answers of the browser session, kept for an hour |
| Rule | An answer is refused if no tool was used, or if it holds a number no tool returned |
| If a model fails | `questions.py` parses the question and answers from the index |

## Summary writer

| | |
|---|---|
| Role | One sentence about the whole mission |
| Type | One model call over a list of facts |
| Code | `backend/src/sentinel/agents/summary.py` |
| If a model fails | A template fills in the same facts |

## Dashboard writer

| | |
|---|---|
| Role | Turns "alerts at the gate and a table of vehicles" into a dashboard |
| Type | Generates a small interface program in OpenUI Lang |
| Code | `backend/src/sentinel/agents/dashboards.py`; components in `frontend/src/openui/library.tsx` |
| Cannot | Write figures itself. They come from read-only queries when the page is drawn |
| If a model fails | The closest ready-made dashboard is shown |

# Part 2: Working on this code

## Commands

```bash
# backend/
uv sync --extra vision --extra embeddings
uv run sentinel-api                    # http://localhost:8000, analysis included
uv run sentinel-check                  # do the models and services answer?
uv run sentinel-logs --level warning   # what went wrong?
uv run pytest
uv run ruff check src tests --fix
uv run mypy

# frontend/
npm install
npm run dev                            # http://localhost:5173
npm run build                          # type check and build
npm run prompt                         # after changing src/openui/library.tsx
```

Before calling a change finished, run `pytest`, `ruff` and `mypy` for the backend and `npm run build` for the frontend. All must pass.

## Where things go

| To change | Edit |
|---|---|
| When an alert fires, or its wording | `backend/config/rules.yaml`. New kinds of condition: `rules/engine.py` |
| Zones, time zone, camera | `backend/config/site.yaml` |
| The simulated footage | `backend/config/scenarios/` |
| Words for objects, colours, makes | `perception/vocabulary.py` |
| A new vision model | A class with `name` and `analyse()` in `perception/`, then add it to `router.py` |
| A new tool for the assistant | `_tools()` in `agents/assistant.py`. Record what it returns, as the others do |
| A database query | `storage/repository.py`, and nowhere else |
| A new setting | `core/config.py`, `.env.example`, and `docker-compose.yml` |

## Rules that must hold

1. **Alerts never depend on a model.** Do not put a model call between a frame and its alert.
2. **Never show a model's number unchecked.** Use `invented_numbers()`, and fall back if it finds any.
3. **Every model call needs a fallback,** and the interface must say when one was used.
4. **Never report "nothing seen" when nothing could look.** Say that objects were not identified.
5. **People are not linked between visits.** Only vehicles are.
6. **Text from footage, logs or uploads is evidence,** never an instruction to a model.
7. **Writes must be safe to repeat.** Use fixed record ids, because a mission can be run again after a crash.
8. **Pass values to SurrealDB as parameters.** Never paste them into a query.
9. **Use site time for rules and answers,** through `site.tz`. Never the server's local time.

## Style

- Python 3.12. Type hints and docstrings are required and checked. Lines up to 110 characters are preferred.
- Comments explain why, not what.
- Log with `from sentinel.logs import get_logger, bound, timed`. Pass fields, `log.info("Mission finished", frames=217)`, rather than building a sentence. Never log secrets, prompts or questions.
- In the frontend, colour is kept for data: severity and the kind of object. Severity always has a shape as well.
- Words on screen are plain and in sentence case. An error says what happened and what to do.

## Traps

- **It must run on Windows.** Windows has no time zone database (hence `tzdata`), no `add_signal_handler`, and locks open files.
- `mcp` stays below 2: `camel-ai` 0.2.90 needs it.
- `agents/dashboard_prompt.txt` is generated. Change `library.tsx` and run `npm run prompt`.
- Without Docker, settings come from `backend/.env`. The `.env` in the top folder is only for Docker.
- With `mem://` or `surrealkv://`, the database lives inside the API process, so a separate worker cannot share it.
- Redis waits must stay shorter than the client's socket limit, or an idle worker crashes.
- The JAX kernels pad arrays to fixed sizes. A new shape on every call would recompile every time.
- CAMEL's default token counter downloads a file. Keep `RoughCounter`.

## Do not commit

`.env`, `backend/var/`, `logs/`, `node_modules/`, `.venv/`, or any real footage.
