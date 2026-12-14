<!-- Modified by the Friday project from OpenJarvis. See NOTICE and LICENSE. -->
<div align="center">
  <img alt="Friday" src="assets/Friday_Horizontal_Logo.jpg" width="420">

  <h1>Friday</h1>
  <p><i>A personal AI assistant built on top of <a href="https://github.com/open-jarvis/OpenJarvis">OpenJarvis</a> (Apache 2.0).</i></p>

  <p>
    <img src="https://img.shields.io/badge/base-OpenJarvis-blue" alt="Base: OpenJarvis">
    <img src="https://img.shields.io/badge/python-3.11%E2%80%933.13-blue" alt="Python 3.11-3.13">
    <img src="https://img.shields.io/badge/inference-NVIDIA%20NIM%20%2B%20Groq-ff5722" alt="Inference: NVIDIA NIM + Groq">
    <img src="https://img.shields.io/badge/license-Apache%202.0-green" alt="License: Apache 2.0">
  </p>
</div>

---

## Overview

**Friday** is a personal assistant designed to sit beside you throughout your daily workflow on Windows. Built on the OpenJarvis agentic runtime and trace/memory primitives, it is tailored to remember your **projects, hackathons, deadlines, and achievements**, surface timely reminders, generate personalized briefings, and learn from your repeated habits.

Friday is a prototype under active development. Its model inference is cloud-first: using a cloud provider does not require running a language model on your computer. Features such as voice capture, reminders, memory, and connected services depend on the active configuration, credentials, and a running backend. See [JOURNEY.md](JOURNEY.md) for the project's history and current direction.

---

## Current Architecture

- **Inference Layer (Cloud-First, Free Tier):**
  - **NVIDIA NIM** (`nvidia/nemotron-3-ultra-550b-a55b`, `minimaxai/minimax-m3.1-flash`, `nvidia/nemotron-3.5-super-vl-120b-a12b`, `meta/muse-glimmer-30b`, `nvidia/nemotron-3.5-bolt-e4b`)
  - **Groq** (`groq/openai/gpt-oss-120b`, `groq/qwen/qwen3.8-27b`, `groq/openai/gpt-oss-20b`, `groq/allam-2-7b`)
  - Swappable multi-engine router (`multi`) with automatic `.env` credential loading (`NIM_API_KEY`, `GROQ_API_KEY`).
- **Backend Server (`src/openjarvis/server`):**
  - FastAPI OpenAI-compatible API server (`friday serve`) with tool-calling agent loop (`orchestrator` / `native_openhands`), SSE streaming, SQLite persistence, and console request/latency logging. The `/v1/capabilities` endpoint reports capabilities and service status for the active configuration.
- **Frontend (`frontend/`):**
  - React 19 + TypeScript + Vite + Tailwind CSS UI featuring a **Nordic Hardware** dark-first theme (with light mode toggle), top hardware telemetry strip, `⌘K` model & cloud key palette, Deep Research mode, Agents, Data Sources, Logs, and Dashboard.

---

## Quick Start

### 1. Configure API Keys
Create a `.env` file in the repository root with your free-tier cloud keys:

```env
NIM_API_KEY=nvapi-...
GROQ_API_KEY=gsk_...
```

### 2. Start the Backend
```powershell
$env:OPENJARVIS_CONFIG = Join-Path (Get-Location) 'configs\openjarvis\config.toml'
uv run --extra server friday serve
```
This selects Friday's checked-in configuration for the current PowerShell session. Omit the environment variable to use your existing OpenJarvis configuration instead.
By default, the API server starts on `http://127.0.0.1:8005` with live request and engine telemetry logs. The active configuration or `--port` can override this.

The checked-in configuration allows streamed agent requests up to 300 seconds. Change `agent_stream_timeout_seconds` under `[server]` in the configuration you use and restart the backend to adjust it. Other configurations default to 120 seconds. The value must be a positive finite number. This controls the total agent-stream deadline; individual tools and providers can have shorter limits.

The desktop app also defaults to port 8005. If that port is occupied, set `FRIDAY_API_PORT` to an unused port before starting the app; its desktop-managed backend will use the same port. If connecting to a separately started backend, start it on that port as well. The value must be between 1 and 65535.

### 3. Start the Frontend (Dev Mode)
```powershell
cd frontend
npm install
npm run dev
```
Open `http://localhost:5173` in your browser (or run `npm run build` to bundle into `src/openjarvis/server/static/`).

For Windows voice capture with Deepgram, configure `DEEPGRAM_API_KEY` and start the backend with `uv run --extra server --extra speech-cloud friday serve`. The hotkey defaults to double-tapping Right Ctrl. To use local Whisper instead, start it with `uv run --extra server --extra speech friday serve`. The Today page shows whether the hotkey listener started.

Daily reminders run at 8:00 AM in the computer's local time while the backend is running. If Friday starts later that day, it checks for missed reminders on startup. The time and deadline window can be changed in the active `[reminders]` configuration.

Web reminders need no additional credentials. To also send reminders by email, set `SMTP_HOST`, `SMTP_PORT`, `EMAIL_USERNAME`, and `EMAIL_PASSWORD` in `.env`. For Telegram delivery, set `TELEGRAM_BOT_TOKEN` and `TELEGRAM_CHAT_ID`. To receive `/capture` messages as well, enable the Telegram channel in the active config and restrict it to your chat:

```toml
[channel]
enabled = true
default_channel = "telegram"

[channel.telegram]
allowed_chat_ids = "YOUR_TELEGRAM_CHAT_ID"
```

### 4. Run Tests
```powershell
# Friday backend unit tests (offline, mocked)
$env:PYTHONPATH="src;.venv\Lib\site-packages"; pytest tests/server/test_cloud_key_setup.py tests/tools/test_item_store.py tests/capture/test_quick_capture.py tests/reminders/test_reminders.py tests/reports/test_morning_brief.py tests/learning/test_repetition.py -q

# Live cloud endpoint tests (requires network + .env keys)
$env:PYTHONPATH="src"; uv run pytest tests/engine/test_cloud_endpoints.py -v

# Frontend unit tests
cd frontend; npm test
```

---

## Implementation Status & Roadmap

The features below have implementations and tests, but the full product still needs end-to-end validation with live cloud providers and the packaged desktop application. Availability depends on configuration; see [AGENT_ROADMAP.md](AGENT_ROADMAP.md) for the eight-phase assistant roadmap, [PLAN.md](PLAN.md) for the original product scope, and [JOURNEY.md](JOURNEY.md) for progress and changes in direction.

Phases 1 and 2 established cloud-error handling and Friday's identity and capability awareness. Phase 3's reliable-action prototype milestone is complete for the documented chat and item paths, with automated API checks and limited live-cloud and web validation. Broader intent verification, other action paths, visible progress and installed-desktop validation remain open. See the roadmap for the scope and remaining work; Phase 4 focuses on context and multi-step reasoning.

### Agent reliability

- Agent-backed chat reports tool failures conservatively and streams tool attempts and reported outcomes as the agent works.
- Common item-create, update and deletion success claims are withheld if the agent did not report a corresponding successful item-store operation.
- Recognizable requests to create two to five items of one category are checked against distinct item IDs before a completion claim is presented.
- Clear item-change or reminder commands in ordinary tool-less chat receive an unavailable message. Common generic completion replies are checked against reported item writes and reminder support.
- A saved item is not treated as proof that a separate reminder was scheduled. The current guard conservatively treats common reminder-scheduling claims as unverified in agent-backed chat.
- Repeated identical item creations in a single agent run are deduplicated. The Today form and item API also support retry-safe item creation with an idempotency key.
- Agent-backed chat API callers can reuse a `request_id` when retrying the same request to deduplicate identical item-creation calls across requests. For creations tracked with the current key format, changed details at the same position are rejected, and later attempts cannot add new item creations after one has been recorded. The chat interface offers an explicit retry after an interrupted or uncertain request and preserves its original identity and input within the browser session. Use a new ID for a new request.
- On keyed agent-chat retries, selected built-in read-only tools and protected item creation can run; other action tools are blocked when their previous outcomes cannot be verified. If no action was recorded, a replacement attempt can proceed. Review what happened before submitting a new request for unfinished actions.
- When multiple saved items have the same title, agent-backed chat asks for an item ID before updating or deleting one.
- When a request contains exactly one item-shaped ID, item updates and deletions are rejected if the agent selects a different ID.
- Requests with multiple IDs or multiple quoted saved item titles require clarification. Common explicit negations of item creation, update and deletion are also checked before the item tool runs.
- Chat warns when an interrupted or failed request may have already started an action. Cancellation prevents queued tools from starting, but an action already running can still finish.
- Text-capture API callers can reuse an `Idempotency-Key`; redelivered capture messages with stable channel, conversation and message IDs reuse the original item. Older browser-only items also use a stable recovery key.

For `POST /v1/items/capture`, use a new `Idempotency-Key` for each new capture and reuse it with the same text when retrying. The API returns the original result for a repeated request, `409` if the key is reused with different text, and `410` if the original item was later deleted. Unkeyed capture requests do not have this retry protection.

These protections have limits: unkeyed requests, voice capture, other action paths, and some earlier retry records can still lead to repeated actions. A changed tool-call order or a blocked tool can prevent a retry from finishing. Verification and negation checks do not cover every wording or prove that a created item matches the request. Tool-less refusals apply to recognizable commands in ordinary chat, not caller-supplied system prompts or client-supplied tool calls. Live tool progress is limited to supported agent-backed chat paths. Check the result before retrying an uncertain action.

### v1 Status
1. **Cloud Model Setup & Tests:** Swappable NIM/Groq inference backed by [test_cloud_key_setup.py](tests/server/test_cloud_key_setup.py) and [test_cloud_endpoints.py](tests/engine/test_cloud_endpoints.py).
2. **Item Store (SQLite + Tool + API):** Tracks `hackathon`, `project`, `task`, and `achievement` items with title, type, due date, status, `needs_update` flag, and notes via [item_store.py](src/openjarvis/tools/item_store.py), `item_store` agent tool, and `/v1/items` routes.
3. **Quick Capture Flow:** Windows `Right Ctrl` double-tap hotkey listener ([hotkey_listener.py](src/openjarvis/capture/hotkey_listener.py)), configurable Whisper or Deepgram STT ([quick_capture.py](src/openjarvis/capture/quick_capture.py)), Telegram `/capture` fallback ([telegram_fallback.py](src/openjarvis/capture/telegram_fallback.py)), and `POST /v1/items/capture`.
4. **Smart Reminders:** Daily overdue/upcoming deadline checks and resume/portfolio update reminders ([service.py](src/openjarvis/reminders/service.py)) with configured delivery and `/v1/reminders` routes.
5. **Personalized Reports:** Morning brief and custom reports ([morning_brief.py](src/openjarvis/reports/morning_brief.py)) built from your saved items and remembered include/exclude preferences via `/v1/brief`.
6. **Repetition Learning:** Tracks repeated requests/patterns ([repetition.py](src/openjarvis/learning/repetition.py)) and proposes confirmation-gated rules after 3 repeats via `/v1/repetitions`.

### Later / v2
- **Finance (Bills & Income):** Manual voice/text tracking of recurring or one-time bills and expected income (deferred to v2).
- **Achievement Prompts:** Post-win/project prompts to update resume or portfolio items.
- **Interactive Career & Workload Discussion:** Grounded in your saved item history.
- **Schedule Generation:** Daily/weekly time-blocking suggestions derived from open tasks and deadlines.

### Out of Scope
- Automated portfolio/resume file export.
- Local LLM inference (v1 uses cloud endpoints).

---

## Base Project & Attribution

This project is built on **[OpenJarvis](https://github.com/open-jarvis/OpenJarvis)** (*Personal AI, On Personal Devices*), created as part of the Intelligence Per Watt initiative at Hazy Research and the Scaling Intelligence Lab at Stanford SAIL.

<details>
<summary>OpenJarvis Citation</summary>

```bibtex
@misc{saadfalcon2026openjarvispersonalaipersonal,
      title={OpenJarvis: Personal AI, On Personal Devices}, 
      author={Jon Saad-Falcon and Avanika Narayan and Robby Manihani and Tanvir Bhathal and Herumb Shandilya and Hakki Orhun Akengin and Gabriel Bo and Andrew Park and Matthew Hart and Caia Costello and Chuan Li and Christopher Ré and Azalia Mirhoseini},
      year={2026},
      eprint={2605.17172},
      archivePrefix={arXiv},
      primaryClass={cs.LG},
      url={https://arxiv.org/abs/2605.17172}, 
}
```

</details>

## License

[Apache 2.0](LICENSE)

See [NOTICE](NOTICE) for attribution and [licensing preparation](docs/licensing/README.md) for the current redistribution review.
