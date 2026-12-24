# MetricAI in Friday

Friday records one event per AI provider attempt. An agent run that tries NVIDIA NIM, gets a 429, then receives 120 input and 30 output tokens from Groq has two attempts, one session, and 150 known tokens. The failed call's usage remains unknown. The session close carries no usage. Ordinary backend traffic, server errors, SSE connections, tool orchestration, local lookups and cached results create no usage events.

## Enable a Friday workspace

1. Create a dedicated MetricAI project. Turn off [prompt and output storage](https://metricai.live/docs/settings/data-privacy). Keep the secret out of version control and the frontend.
2. Set both `FRIDAY_METRICAI_ENABLED=true` and `METRICAI_API_KEY` in the repository root's ignored `.env` file. The [shipped configuration](configs/friday/config.toml) resolves `[metricai].env_file` relative to the TOML file. When the local switch is present, Friday uses the key from that same file exclusively. If the switch is absent, the TOML setting `enabled` controls export and Friday uses the server process's `METRICAI_API_KEY`. The default is off.
3. From the project root, start Friday with the optional SDK. Keep any other extras your deployment uses.

```powershell
$env:FRIDAY_CONFIG = Join-Path (Get-Location) 'configs\friday\config.toml'
uv run --extra server --extra inference-cloud --extra metricai friday serve
```

4. Open **Dashboard → AI usage**. Refresh after a chat. Copy the run ID into [MetricAI Runs](https://metricai.live/docs/dashboard/runs) and check the provider, model, attempts, tokens and charges. The local read-only endpoint `GET /v1/telemetry/ai` shows recent calls and delivery health. Queue totals include session-close records.
5. Review [model pricing](https://metricai.live/docs/settings/model-pricing) for all six configured routes. Compare a known usage example with provider billing before marking a rate verified. Use **verified**, **free** or **unpriced** as local labels. The default is **unchecked**. Labels never assign prices or invent a zero cost. For example, to flag a missing rate, add the following table using the provider and resolved model shown in Friday.

```toml
[metricai.pricing]
"groq:openai/gpt-oss-120b" = "unpriced"
```

## How counting works

- NVIDIA calls use the public model ID requested on each attempt for pricing. NVIDIA can return a different deployment name, such as `private/nvidia/nemotron-3.5-super-120b-a12b` for `nvidia/nemotron-3.5-super-vl-120b-a12b`. MetricAI receives that returned ID in `metadata.original_model_id`. Use the public ID and provider `nvidia` for the workspace rate.
- [Provider adapters](src/friday/core/ai_metering.py) capture model calls, first-token timing, outcomes, and reported usage. Streaming updates replace earlier snapshots. Missing fields remain unknown. No data is inferred from generated text. The [manual SDK](https://metricai.live/docs/guides/manual-tracking) sends usage metadata only. Prompts, responses, tool arguments, URLs and raw provider errors stay out of these events.
- [Sessions](https://metricai.live/docs/guides/sessions) group model calls in one execution. Agent, tool, step and parent tags identify the caller. The local installation has an opaque identity per database and project key. No session is exported for an execution with zero AI calls.
- Each provider retry or fallback gets a new event ID. The HTTP hooks on supported provider clients only observe explicitly scoped model calls. Friday's [SQLite outbox](src/friday/telemetry/metricai_export.py) reuses the [same idempotency key](https://metricai.live/docs/platform/idempotency) for every delivery attempt, including after restart. SDK provider instrumentation, buffering and SDK delivery retries are disabled. Avoid a second proxy or automatic tracker for the same clients.
- The outbox defaults to `metricai.db` under the Friday configuration directory. Set `db_path` under `[metricai]` to change it. A worker retries missing acknowledgements with backoff, drains briefly on shutdown, and resumes when the same key and database are available. Drain the queue before rotating keys. Old events never move to a different credential. The queue holds 10,000 pending events per key and keeps 200 recent delivered events. Storage failures or a full queue can drop events. Check the dashboard counters. Inference continues during a MetricAI outage.
- Set `FRIDAY_METRICAI_ENABLED=false` in the same file and restart to stop export. Friday's local usage recording is independent. Pending data stays in SQLite. To resume delivery, enable the same configuration again.

<details>
<summary>Implementation checklist by call path</summary>

| Boundary | What to capture |
| --- | --- |
| [Agents](src/friday/agents/native_openhands.py), [specialists](src/friday/agents/specialists/coordinator.py) and [tools](src/friday/tools/_stubs.py) | Label AI calls by role and purpose, such as planning, [research](src/friday/server/research_router.py) or verification. Local steps and cached results generate no usage events. |
| [NIM](src/friday/engine/nim.py), [cloud](src/friday/engine/cloud.py) and [fallbacks](src/friday/engine/multi.py) | Cover `generate`, `stream` and `stream_full`. Preserve provider-reported tokens before estimation, including usage-only final chunks. Record model, first-token latency and provider outcome once per attempt. Missing usage stays unknown. |
| [Embeddings](src/friday/memory/search.py), [voice](src/friday/speech) and [AI search](src/friday/tools/web_search.py) | Report tokens, audio seconds, characters or credits only for actual AI service calls, such as OpenAI embeddings, Deepgram transcription or Tavily search. |
| [Direct model clients](src/friday/agents/hybrid), CLI, SDK and background jobs | Check for AI calls that bypass the main engine. Require each new AI client to use the same metering path. |

</details>

## Verification and limits

[Offline tests](tests/telemetry/test_ai_metering.py) exercise actual provider clients against mock transports, including internal retries, streaming fallback, cancellation, concurrent runs and delivery replay. Run them with the project's development dependencies.

```powershell
uv run --extra server --extra dev --extra inference-cloud --extra metricai pytest -q tests/telemetry/test_ai_metering.py
```

The instrumented Python runtime covers Friday's configured routes. Separate services and subprocesses can expose less information. Claude Code and OpenCode use individual assistant-message reports where available. Requests and retries hidden inside external runners or opaque SDK transports cannot be reconstructed from aggregate totals. These totals are never added a second time.

Before production, verify real ingestion, project rates, any custom fees and [spend alerts](https://metricai.live/docs/controls/alerts) in MetricAI. Pricing for custom units depends on workspace support. Reporting after a call cannot enforce a hard spending cap.
