# Verified local task creation

Friday can now create a task directly from a standalone title-only request such as `Could you add a task called "Order badges"?` The [existing recognizer](../../src/friday/agents/task_confirmation.py) requires an explicit quoted title of at most 100 word characters, spaces or hyphens. The [native agent](../../src/friday/agents/native_openhands.py) checks for a fresh Chat request with an ID, an attempt and a message fingerprint, a single writable built-in item store, and no prior tool results. Earlier conversation, memory context, custom instructions, retries and additional actions keep their existing routes.

The [executor](../../src/friday/tools/_stubs.py) handles permissions, cancellation, ownership and duplicate protection. Before it publishes a successful tool result or records an action receipt, it checks the returned title, item type, open status and absence of extra details. The [item store](../../src/friday/tools/item_store.py) must also match the receipt to the original keyed write and the current record. An attempted local write ends the turn, including on error. Friday never asks a model to repeat that write.

A repeated request ID follows existing retry handling and can invoke a model. The same stored creation is reused when its input matches. An uncertain earlier outcome still produces an `unverified_action` warning on retry. A separate request ID can intentionally create another task with the same title.

## Offline checks

The final offline run passed 397 tests with outbound connections blocked. The [failure and duplicate tests](../../tests/server/test_local_task_creation.py) cover rejected writes, ownership loss, exceptions, missing or fabricated receipts, mismatched or changed items, unavailable verification, and a response lost after the write committed. The tests check JSON and streaming results, including the absence of a premature success event. They also check that requests outside the local path retain model selection.

| Release suite, per transport | [Previous](verified-local-execution.md) | Local creation |
| --- | ---: | ---: |
| Conversations passing | 70/70 | 70/70 |
| Fully local | 62 | 63 |
| Scripted model calls | 10 | 9 |
| Outbound requests | 0 | 0 |

The additional timing rehearsal ran the [add case](../../tests/release/cases.py) against a scripted provider. A single cold rehearsal took 308.30 ms before and 412.08 ms after. Two more pairs ran in alternating order with fresh processes and profiles. The first Chat in each process took 408.78–811.61 ms before and 340.93–391.79 ms after. The 12 warm requests per version had medians of 219.12 ms before and 127.77 ms after. These measurements include local machine variation. The offline calls used no model tokens and cannot estimate network latency.

## Provider checks on 25 December 2026

The [recorded runs](local-task-creation.csv) use the streaming `add` case at temperature zero. Each version ran in a fresh process with its own temporary profile. The baseline was `3c35d69c`. The after version used the same snapshot with only the task implementation and tests applied, isolating concurrent workspace changes. Each baseline allowed a single provider request. Each optimized run loaded the corresponding provider adapter with a hard cap of zero outbound requests. Neither attempted a send.

| Provider selected | API calls | Input tokens | Output tokens | Client ms | Latency decrease | Checks |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Groq GPT-OSS 120B | 1 → 0 | 1,428 → 0 | 77 → 0 | 1,024.65 → 280.45 | 72.6% | 3/3 → 3/3 |
| NIM Nemotron 3.5 Super VL 120B | 1 → 0 | 1,918 → 0 | 85 → 0 | 4,567.20 → 356.85 | 92.2% | 3/3 → 3/3 |

Both baseline calls returned HTTP 200. Together they used 3,508 tokens. Groq reported a 162.856 ms queue, 57.888 ms of prompt processing and 94.296 ms of generation within a 519.524 ms request. NIM took 4,287.906 ms and supplied no phase durations. The local runs avoided these requests entirely. Each provider has one live sample, so the percentage differences include network, service and machine variation.

The three checks covered the title, the offer to add a deadline or notes, and exactly one item-store operation. The independent store grader verified one new open task with the requested title and no other changes. All four replies matched the prior optimized answer after trimming outer whitespace.

The CSV distinguishes simulated model calls from actual network requests. Tokens are provider usage only. Blank provider timing fields indicate either no request or an unreported duration. The first and warm series ran in before/after order in block 1 and the reverse order in block 2. The timestamp field is blank for those repeated offline measurements.

## Repeat offline

Run from the repository root with the development dependencies installed.

```powershell
.\.venv\Scripts\python.exe -m pytest -q tests/server/test_local_task_creation.py tests/server/test_chat_item_retry.py tests/agents/test_task_confirmation.py tests/agents/test_tool_selection.py tests/server/test_phase4_action_receipts.py tests/server/test_phase4_intent.py tests/server/test_agent_tool_failure_reporting.py tests/tools/test_item_store.py tests/tools/test_item_selection.py tests/tools/test_item_create_deduplication.py tests/telemetry/test_chat_latency.py tests/release/test_gate.py tests/release/test_history_cases.py
```
