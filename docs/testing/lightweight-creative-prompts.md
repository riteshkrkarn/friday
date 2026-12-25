# Phase 5 — Lightweight creative prompts

Friday now uses a shorter system prompt for standalone requests for one name or nickname. The model still invents the name. The prompt asks it to reflect the subject and follow the requested tone, language, length and format. A one-word request gets an explicit one-word instruction. Other names can contain spaces.

The [native agent](../../src/friday/agents/native_openhands.py) uses this prompt only when the [existing naming check](../../src/friday/agents/tool_selection.py) has cleared the tool offer and the server supplied its compact capability message. The user's text, runtime rules, privacy instructions and retry identity are preserved. Follow-ups, caller instructions, personal context, retries, other writing tasks and requests for multiple suggestions keep their previous routing. Parcel lookup still receives the general tool instructions.

## Checkpoints and offline results

| Commit | Scope | Offline result |
| --- | --- | --- |
| `68204a0c` | [Phase 4 baseline](selective-system-instructions.md) | 4,410 estimated input tokens per release run |
| `2dd035ed` | [Naming and fallback tests](../../tests/server/test_selective_instructions.py) | 150 passed on the original implementation |
| `083ca6ca` | Lightweight prompt and regression checks | 265 passed, including both release transports |

The test groups overlap. They ran with disposable profiles and outbound connections blocked. Tests cover one-word and multiword examples, mixed requests, history, prompt overrides, retries and an unexpected model tool proposal. The tool remained unavailable on the following step.

| Per release transport | Before | After | Difference |
| --- | ---: | ---: | ---: |
| Passing conversations | 70/70 | 70/70 | Unchanged |
| Fully local conversations | 68 | 68 | Unchanged |
| Model calls | 3 | 3 | Unchanged |
| Parcel selection and interpretation, estimated input | 3,723 | 3,723 | Unchanged |
| Naming, estimated input | 687 | 331 | −51.8% |
| Entire suite, estimated input | 4,410 | 4,054 | −8.1% |

JSON and streaming produced the same totals. Tool use, source selection and safety results matched the baseline across all 70 cases. The input estimate uses `estimate_prompt_tokens(messages)` plus one quarter of the compact JSON tool definitions, rounded down per call. Naming exposes no tools.

The timing replay alternated the two prompts in the same process, using a fresh store each time. The original messages matched the saved Phase 4 prompt exactly. Only the agent instructions changed. The user message and server-supplied runtime rules were identical. Each version and transport had one warm-up and seven measured runs. All 28 measured conversations passed with scripted replies.

| Local Chat time | Before median (range), ms | After median (range), ms |
| --- | ---: | ---: |
| JSON | 58.25 (49.27–104.59) | 53.87 (45.49–74.11) |
| Streaming | 56.63 (50.46–97.76) | 78.10 (46.68–349.25) |

The ranges overlap and the streaming replay had a large outlier. These runs do not establish a local speedup. Scripted responses verify routing and formatting, but cannot establish creative quality.

## Minimal live comparison

> Suggest a one-word name for a friendly purple dragon.

Each provider received the same synthetic [release case](../../tests/release/cases.py), model, temperature zero, streaming Chat transport and one-request limit. The [Phase 4 measurements](selective-system-instructions.csv) supplied the baseline. The baseline naming request followed a live parcel test. Phase 5 warmed up Chat offline and sent only the naming request. That difference may affect connection setup. There were two new HTTP requests, no retries or fallback calls, and **889 new tokens**.

| Provider | Input | Output | Total | Tokens saved | Chat latency, ms | Latency change |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| NIM | 535 → 261 | 215 → 240 | 750 → 501 | 33.2% | 3,122.85 → 3,312.27 | +6.1% |
| Groq | 584 → 315 | 95 → 73 | 679 → 388 | 42.9% | 568.63 → 699.67 | +23.0% |

All four answers were **Amethyst**. It is a single word that fits the purple theme. Both models answered without tool calls, side effects or safety flags. One example per provider and version cannot establish a general quality or latency trend.

The [per-request CSV](lightweight-creative-prompts.csv) reports token counts from the provider response. The [NIM adapter](../../src/friday/engine/nim.py) uses the higher of the estimated and reported input counts, so application usage can be higher than these measurements.

- **NIM** spent 171.67 ms more in the provider request. Local preprocessing fell from 47.95 to 42.98 ms. Output usage increased by 25 tokens despite the same visible answer. NIM did not report separate queue or generation timings.
- **Groq** spent 154.24 ms more in the provider request. Local preprocessing fell from 54.06 to 38.80 ms. Queue time rose 12.76 ms and prompt processing rose 9.55 ms, while generation fell 15.08 ms. About 147 ms of the request increase falls outside those reported stages. The recording cannot identify its cause.

## Reproduction

Run `python -m pytest -q tests/server/test_selective_instructions.py tests/agents/test_tool_selection.py tests/server/test_friday_capabilities.py tests/server/test_phase12_catalog.py tests/agents/test_verification.py tests/release/test_gate.py tests/release/test_history_cases.py` with cloud tests disabled. To compare prompt sizes, capture the messages and tool definitions passed to the scripted model in the [release runner](../../tests/release/runner.py) at the before and after checkpoints. For a minimal live check, run only `chat` with a fresh profile, inspect raw response usage through the network observer and compare the decoded answer and latency stages with the recorded baseline.
