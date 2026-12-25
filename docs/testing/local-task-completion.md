# Verified local task completion

Friday now handles “Please mark the task Proofread done.” with a local lookup and one status update. [Phase 2](local-task-lookup.md) still required a model request to propose the update. Phase 3 removes that request for a fresh, journaled Chat when the command and the parsed intent agree, there is one active match, and the built-in task store is writable.

## What counts as success

1. [Check the selection](../../src/friday/agents/task_confirmation.py). Missing or duplicate titles prompt for clarification. Completed and archived tasks get a status response. These cases perform no write. A unique open or in-progress task supplies its ID and version.
2. [Check again before writing](../../src/friday/tools/item_tools.py). The normal executor refreshes permissions. Under the SQLite write lock, Friday checks the selected item, title collisions, request ownership and version. A concurrent edit stops completion. Only the status changes to `done`, along with the normal update timestamp.
3. [Verify the write](../../src/friday/tools/item_store.py). The store commits the update and a keyed change receipt in the same transaction. The receipt binds the request to the task ID, original version and status change without copying task text. The executor checks the returned row against that receipt and the current record, then records the Chat receipt before reporting success.

If verification fails, the attempt ends without another write or a model fallback. The existing retry path can use a model for reconciliation. It blocks repeat updates, including after a lost response or an intervening reopen. Contextual requests, IDs and compound actions keep their existing handling.

## Offline comparison

| Per transport | Phase 2 | Phase 3 | Change |
| --- | ---: | ---: | ---: |
| Passing conversations | 70/70 | 70/70 | Unchanged |
| Entirely local conversations | 67 | 68 | +1 |
| Scripted model calls | 4 | 3 | −25.0% |
| Estimated input tokens | 7,652 | 5,838 | −23.7% |
| Named completion calls | 1 | 0 | −100% |
| Named completion estimated input | 1,814 | 0 | −100% |

Both JSON and streaming used the same tools and sources as the recorded [Phase 2 run](local-task-lookup.md). Only `done` changed call count. The remaining three calls cover parcel tracking (2,326 and 2,349 estimated input tokens) and creative naming (1,163). These estimates use `estimate_prompt_tokens(messages)` plus the compact tool schema length divided by four, rounded down per call. They exclude output.

In separate streaming replays with a scripted model, the first run took 416.56 ms before and 523.17 ms after. Over the next seven runs per version, median Chat time was 304.57 → 238.43 ms and median tool time was 17.97 → 16.99 ms. The warm ranges overlapped (200.52–657.41 and 218.14–465.17 ms). Machine load varied, so the local timing difference is inconclusive. All 16 responses matched after normalizing the generated ID.

The [integration tests](../../tests/server/test_local_task_lookup.py) cover duplicate and missing items, active and inactive states, access revocation, concurrent edits, a superseding attempt, failed dispatch, fabricated and mismatched receipts, and a lost response after commit. A SQLite trigger rejected the change receipt after the SQL update and the entire row rolled back. Forced repeat proposals left the saved record and timestamp intact, including when the user reopened the task.

The focused run passed 75 tests, followed by the separate rollback check. The broader run initially mixed in partial edits to answer verification. Five fallback and history checks failed there. All five passed on the isolated Phase 3 code, along with both full release runs. A separate integration run with the completed verification changes in `f7a6042d` passed 116 tests, including those five and the rollback case. The offline harness blocked external network access and logged zero attempted connections.

Two unrelated [long-chat telemetry assertions](../../tests/telemetry/test_chat_latency.py#L313) still expect 34 messages and receive 36, in both JSON and streaming. A separate rerun on unchanged `9137d5dd` reproduced both failures. Their expectations are unchanged.

## Provider comparison

The [release runner](../../tests/release/runner.py) ran the streaming `done` case at temperature zero, once per version and provider. The baseline was `9137d5dd` and the comparison added only Phase 3 to that snapshot. Each run used a new synthetic database, profile and request ID. The direct NIM and Groq baselines each allowed one HTTP request. The optimized runs loaded the same provider adapters with outbound requests capped at zero. They did not contact a provider.

The [CSV](local-task-completion.csv) records model names, provider-reported usage, end-to-end Chat time and stage timings. Blank provider fields mean unavailable or inapplicable. Zero tokens follow from zero sends. The four checks cover the correct title and ID, explicit done confirmation, exactly two item-store operations with no external sources, and [only the intended status change](../../tests/release/scoring.py) with all other records preserved.

| Provider | Requests | Input | Output | Total tokens | Chat time (ms) | Time saved | Checks |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| NIM | 1 → 0 | 1,999 → 0 | 87 → 0 | 2,086 → 0 | 4,258.55 → 281.56 | 93.4% | 4/4 → 4/4 |
| Groq | 1 → 0 | 1,487 → 0 | 153 → 0 | 1,640 → 0 | 1,001.60 → 379.32 | 62.1% | 4/4 → 4/4 |

The entire comparison used two API calls and 3,726 tokens. Both baselines proposed exactly one `update`. All four runs returned the same confirmation after replacing the generated ID with a placeholder.

> Marked `Proofread` (`<ID>`) as done.

Avoiding the remote request removed 3,929.62 ms of waiting for NIM and 624.12 ms for Groq, including Groq's reported 154.21 ms in queue. NIM did not supply a queue breakdown. The local runs still include both tool operations, validation and Chat overhead. With one sample per provider and version, these times describe this run only. Both optimized runs use the same local path.

## Reproduction

Run `python -m pytest -q tests/server/test_local_task_lookup.py tests/agents/test_task_confirmation.py tests/release/test_gate.py` with cloud tests disabled. For the provider comparison, use the [release runner](../../tests/release/runner.py) with only `done` and a fresh temporary store per run. Set the request temperature to zero. Observe the HTTP usage fields through `Network.observe`, cap the baseline at one request and set `network.cap = 0` after loading each optimized adapter. Require zero attempted sends on the local path. Compare normalized replies and verified record changes as well as call counts.
