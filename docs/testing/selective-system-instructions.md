# Phase 4 — Selective system instructions

Friday can omit the workflow directory and product feature list for two kinds of fresh Chat requests. A standalone creative naming request still goes to the model. A standalone parcel-location question with a single tracking reference still uses dynamic tool selection and model interpretation of the result.

The [server](../../src/friday/server/capabilities.py) preserves the rules for permissions, connected services, reminders and verified actions. The [agent](../../src/friday/agents/native_openhands.py) can substitute the shorter server-generated message only on the standard native path. History, extra instructions, personal context, retries, custom prompts and ambiguous requests retain their existing handling. [Delivery recognition](../../src/friday/agents/tool_selection.py) neither selects a tool nor supplies a tracking ID. The request fingerprint stays unchanged.

## Checkpoints

| Commit | Change | Offline checks at this step |
| --- | --- | --- |
| `70b32307` | Before Phase 4 | Same application code as `ae671855` |
| `60527f15` | Separate optional product help from shared rules | 11 passed |
| `46e80b33` | Enable the shorter prompt for standalone naming | 139 passed |
| `9df2bc8f` | Extend it to single parcel-location questions | 138 passed |

Test groups overlap. The [regression tests](../../tests/server/test_selective_instructions.py) include custom instructions, retries, setup questions, ambiguous and multiple IDs, mixed actions, tool schemas and delivery results. The benchmarks used disposable profiles and the Phase 4 files from these commits, isolated from unrelated provider changes in the working tree.

## Offline comparison

Both JSON and streaming passed **70/70 conversations**. Each transport still had 68 fully local conversations and three scripted calls. Tool and source sequences matched the [Phase 3 baseline](local-task-completion.md) on every case. External connections were blocked. The release suite attempted none.

| Estimated input per transport | Before | After | Saved |
| --- | ---: | ---: | ---: |
| Parcel tool selection | 2,326 | 1,850 | 476 |
| Parcel result interpretation | 2,349 | 1,873 | 476 |
| Creative naming | 1,163 | 687 | 476 |
| **Total** | **5,838** | **4,410** | **1,428 (24.5%)** |

The estimate uses `estimate_prompt_tokens(messages)` plus the compact JSON tool schema length divided by four, rounded down per call. All three recorded prompts matched after removing exactly the two directory sections from the baseline. Every tool definition, tool result and user message was unchanged. No output token reduction is assumed.

| Median offline Chat time | JSON before | JSON after | Streaming before | Streaming after |
| --- | ---: | ---: | ---: | ---: |
| Parcel | 103.22 ms | 90.93 ms | 90.66 ms | 92.49 ms |
| Naming | 70.08 ms | 62.64 ms | 67.28 ms | 63.60 ms |

Each version used one warm-up and seven measured runs per case and transport. These were separate local runs with a scripted model and synthetic delivery tool. The small differences include machine variability. They do not establish a provider latency improvement.

## Live verification

Each provider ran both synthetic streaming conversations once at temperature zero. The cap was two calls for the parcel and one for naming. The comparison used the existing offline baseline to conserve quota. No fresh live baseline was collected, so the 24.5% estimate applies to offline prompt sizes only.

| Provider | Conversation | Requests | Input | Output | Total | Chat time | Result |
| --- | --- | ---: | ---: | ---: | ---: | ---: | --- |
| NIM | Parcel | 2 | 4,333 | 123 | 4,456 | 2,854.26 ms | Sample depot |
| NIM | Naming | 1 | 535 | 215 | 750 | 3,122.85 ms | Amethyst |
| Groq | Parcel | 2 | 2,849 | 145 | 2,994 | 1,210.88 ms | Sample depot |
| Groq | Naming | 1 | 584 | 95 | 679 | 568.63 ms | Amethyst |

All six HTTP requests succeeded. Both providers received five tool definitions on both parcel steps, chose the correct tool with the exact ID `P-821` once and reported the returned location. Neither received tools for naming. Both gave one word related to the requested purple dragon. The grader checks naming format only. These observations cannot establish broader creative quality. No unrelated sources, task changes or safety flags were recorded.

Total usage was **8,879 tokens** across six requests. The [per-request CSV](selective-system-instructions.csv) uses actual provider response fields. For naming, NIM reported 535 input tokens while the [adapter](../../src/friday/engine/nim.py) recorded 687 because it uses the larger of the estimate and provider value. Conversation times and checks appear on the first row of each conversation. Empty provider timing fields were unavailable.

## Reproduction

Run `python -m pytest -q tests/server/test_selective_instructions.py tests/server/test_phase12_catalog.py tests/agents/test_tool_selection.py tests/release/test_gate.py` with cloud testing disabled. To compare prompt sizes, record the messages and tool definitions at each scripted call in the [release runner](../../tests/release/runner.py) for `parcel` and `chat` at the before and after checkpoints. For live verification, restrict the same cases to the selected provider and the caps above. Inspect response usage with the network observer and verify the result with the [release grader](../../tests/release/scoring.py).
