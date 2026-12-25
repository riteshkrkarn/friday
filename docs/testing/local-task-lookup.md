# Local lookup for named task completion

For a fresh request such as “Please mark the task Proofread done.” Friday now looks up the title locally. The model still proposes the update. A successful change still requires the normal executor, permission checks, selection lock and verified store result.

The [agent](../../src/friday/agents/native_openhands.py) uses this path only when the explicit command and item intent agree on one task, the built-in store is writable, and the request is journaled. Requests with history, overrides, retries, ambiguous references, explicit IDs or compound actions retain their existing handling.

The [store](../../src/friday/tools/item_tools.py) uses the same exact-title query as the update guard. This avoids the ordinary 50-row list limit and excludes matches based on notes or substrings. With no matching task Friday asks for the exact title or ID. Multiple items with that title prompt for an ID, including collisions between a project and a task. Completed and archived tasks get a status response. These cases skip generation and perform no write.

For a single active task, only its title, ID and type appear in the tool result sent to the provider. [Validation](../../src/friday/agents/task_confirmation.py) requires one proposed update of that ID to `done` without additional changes. A second lookup, a different ID, an unrelated operation, or a success claim without an update cannot write a record. Friday checks the live store again during execution. A failed update ends the attempt.

## Offline results

| Per release transport | [Before](local-planning.md) | After | Reduction |
| --- | ---: | ---: | ---: |
| Passing conversations | 70/70 | 70/70 | — |
| Conversations entirely local | 67 | 67 | — |
| Scripted calls | 5 | 4 | 20.0% |
| Estimated input tokens | 9,586 | 7,652 | 20.2% |
| Named task calls | 2 | 1 | 50.0% |
| Named task estimated input | 3,748 | 1,814 | 51.6% |

JSON and streaming both passed with zero outbound requests. The `done` case was the only change in call count. Tool and source sequences stayed the same across the 70 cases. The remaining four model calls cover the update decision, two parcel tracking steps and creative naming. Input estimates use `estimate_prompt_tokens(messages)` plus one quarter of the compact tool schema length, rounded down per call. The old prompts cost an estimated 1,771 and 1,977 tokens. The new prompt saves 1,934, including 163 from the smaller tool exchange.

The [integration tests](../../tests/server/test_local_task_lookup.py) and [unit tests](../../tests/agents/test_task_confirmation.py) cover duplicate titles, case variants, missing tasks, non-task matches, archived and completed tasks, more than 20 matches, and a unique task beyond the ordinary list limit. They also cover malformed lookup results, permission loss, a rename or duplicate during generation, incorrect IDs, extra fields, multiple operations and a failed update. No negative test wrote an unintended change.

An initial scripted streaming rehearsal took 478.30 ms before and 1,454.92 ms after. In separate fresh processes, after one warm-up per version, seven more replays per version had median Chat durations of 194.71 and 210.43 ms, respectively (+8.1%). Median tool time was 15.20 and 16.35 ms. These local measurements include normal machine variability and show no local speedup. Both versions returned the same confirmation after normalizing task IDs.

The broader run passed 441 tests. Two pre-existing assertions in [the long-chat latency test](../../tests/telemetry/test_chat_latency.py#L313) expected 34 messages and saw 36 in both JSON and streaming. This reproduced on unchanged `72565ea4`. The assertion remains intact. Independent offline replays on both versions passed the four answer-quality checks, evidence retention and latency accounting in both modes. A separate run with the concurrent context changes in `cbaaaf6a` passed all 61 focused tests for lookup, confirmation and context budgeting.

## Provider comparison

Each version ran the streaming `done` conversation at temperature zero with a fresh synthetic store and request ID. The baseline used `72565ea4`. The after version added only the task changes to the same snapshot, isolating concurrent changes to context handling. The network cap was two provider requests per baseline and one per optimized run. The [per-request CSV](local-task-lookup.csv) uses provider-reported input and output. End-to-end Chat time includes both tool executions, local processing and validation. Conversation fields appear on the first request row only. Blank provider timing fields mean that the provider did not supply that breakdown.

The four checks cover the correct title and ID, confirmed done status, exactly two item-store operations without external sources, and exactly the intended status change with all other records preserved.

| Provider | Requests | Input | Output | Total tokens | Chat ms | Checks |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| NIM | 2 → 1 | 4,094 → 1,999 | 203 → 88 | 4,297 → 2,087 | 3335.25 → 2306.93 | 4/4 → 4/4 |
| Groq | 2 → 1 | 2,997 → 1,487 | 271 → 63 | 3,268 → 1,550 | 1483.62 → 992.74 | 4/4 → 4/4 |

NIM saved 2,210 tokens (51.4%). Chat latency fell by 30.8%. The total time spent waiting for provider calls went from 2808.41 to 1834.49 ms.

Groq saved 1,718 tokens (52.6%). Chat latency fell by 33.1%. The total time spent waiting for provider calls went from 1169.54 to 509.22 ms.

Groq reported 559.06 ms of combined queue time across the two baseline requests and 275.89 ms on the one remaining request. Queue time per request barely changed. Avoiding a second wait accounted for about 283 ms of the 491 ms improvement. NIM supplied no queue breakdown. The two baselines consumed 7,565 tokens combined. The optimized runs consumed 3,637. The full comparison used six API requests and 11,202 tokens.

Both models selected the right ID and returned the same verified confirmation after generated task IDs were normalized. The baselines each called `list` and then `update`. The optimized runs proposed only `update`. The scripted baseline sent a broad list, while the real baselines did not include the two other seeded task titles. Savings in the live runs came mainly from eliminating the first round trip. Only one conversation per provider and version ran, so these timings do not predict average latency.

Models used were NIM `nvidia/nemotron-3.5-super-vl-120b-a12b` and Groq `groq/openai/gpt-oss-120b`. Requests went to each provider directly. No personal tasks were used.

## Reproduction

Run `python -m pytest -q tests/server/test_local_task_lookup.py tests/agents/test_task_confirmation.py tests/release/test_gate.py tests/release/test_context_benchmark.py` with cloud tests disabled for focused coverage. The broader run also included local creation, retries, selection, receipts, failure reporting, item storage, telemetry and conversation history tests.

To compare provider runs, use the [release runner](../../tests/release/runner.py) with only the `done` case and the caps above. Read the HTTP response usage through the network observer and compare the final record set with [the write grader](../../tests/release/scoring.py). The offline checks should pass for this flow before any live requests are enabled.
