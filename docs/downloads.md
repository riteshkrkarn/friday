---
title: Downloads
description: Download the Friday desktop app, browser app, CLI, or Python SDK
---

# Downloads

Friday runs a local server and can use cloud or local models. See the [quick start](https://github.com/riteshkrkarn/friday#quick-start) for the web app.

## Desktop App

Check [Friday releases](https://github.com/riteshkrkarn/friday/releases) for builds for your platform. You can also run the desktop shell from a checkout with the Tauri prerequisites installed.

```bash
git clone https://github.com/riteshkrkarn/friday.git
cd friday/frontend
npm ci
npm run tauri dev
```

## Browser App

Run the full chat UI in your browser. The backend runs on
your machine and the frontend connects via `localhost`.

### One-command setup

```bash
git clone https://github.com/riteshkrkarn/friday.git
cd friday
./scripts/quickstart.sh
```

The script handles everything:

1. Checks for Python 3.10–3.13 and Node.js 18+
2. Installs Ollama if not present and pulls a starter model
3. Installs Python and frontend dependencies
4. Starts the backend API server and frontend dev server
5. Opens `http://localhost:5173` in your browser

### Manual setup

If you prefer to run each step yourself:

=== "Step 1: Clone and install"

    ```bash
    git clone https://github.com/riteshkrkarn/friday.git
    cd friday
    uv sync --extra desktop
    cd frontend && npm install && cd ..
    ```

=== "Step 2: Start Ollama"

    ```bash
    # Install from https://ollama.com if not already installed
    ollama serve &
    ollama pull qwen3:0.6b
    ```

=== "Step 3: Start backend"

    ```bash
    uv run friday serve --port 8000
    ```

=== "Step 4: Start frontend"

    ```bash
    cd frontend
    npm run dev
    ```

Then open [http://localhost:5173](http://localhost:5173).

### What you get

- **Chat interface** — markdown rendering, streaming responses, conversation history
- **Tool use** — calculator, web search, code interpreter, file I/O
- **System panel** — live telemetry, energy monitoring, cost comparison vs. cloud models
- **Dashboard** — energy graphs, trace debugging, cost breakdown
- **Settings** — model selection, agent configuration, theme toggle

---

## CLI

The command-line interface is the fastest way to interact with Friday
programmatically. Every feature is accessible from the terminal.

### Install

```bash
git clone https://github.com/riteshkrkarn/friday.git
cd friday
uv sync
```

### Verify

```bash
friday --version
# jarvis, version 0.1.0
```

### First commands

```bash
# Ask a question
friday ask "What is the capital of France?"

# Use an agent with tools
friday ask --agent orchestrator --tools calculator "What is 137 * 42?"

# Start the API server
friday serve --port 8000

# Run diagnostics
friday doctor

# List available models
friday model list

# Interactive chat
friday chat
```

!!! info "Inference backend required"
    The CLI requires a running inference backend (e.g., Ollama). See the
    [Installation guide](getting-started/installation.md#setting-up-an-inference-backend)
    for setup instructions.

---

## Python SDK

For programmatic access, the `Friday` class provides a high-level sync API.

### Install

```bash
git clone https://github.com/riteshkrkarn/friday.git
cd friday
uv sync
```

### Quick example

```python
from friday import Friday

j = Friday()
print(j.ask("Explain quicksort in two sentences."))
j.close()
```

### With agents and tools

```python
result = j.ask_full(
    "What is the square root of 144?",
    agent="orchestrator",
    tools=["calculator", "think"],
)
print(result["content"])       # "12"
print(result["tool_results"])  # tool invocations
print(result["turns"])         # number of agent turns
```

### Composition layer

For full control, use the `SystemBuilder`:

```python
from friday import SystemBuilder

system = (
    SystemBuilder()
    .engine("ollama")
    .model("qwen3:8b")
    .agent("orchestrator")
    .tools(["calculator", "web_search", "file_read"])
    .enable_telemetry()
    .enable_traces()
    .build()
)

result = system.ask("Summarize the latest AI news.")
system.close()
```

See the [Python SDK guide](user-guide/python-sdk.md) for the full API reference.
