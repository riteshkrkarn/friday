# Friday’s free-model usage plan

Reduce requests and tokens per **correctly completed task**. Fix retries first, then optimize prompts.

## Baseline before implementation

At `db80c5eb`, [70 scripted conversations](tests/release/runner.py) passed in both JSON and streaming. Per run, 43 stayed local and the rest used 31 simulated model calls. All 15 calls offering tools repeated descriptions in the system prompt and function schemas. The text catalog had a median of 3,586 characters.

**One model step made 12 simulated attempts.** When [six configured models](configs/friday/config.toml) returned HTTP 429 with a one-second wait, the [router](src/friday/engine/multi.py) tried all six and the [agent](src/friday/agents/native_openhands.py) repeated the sequence. Friday’s [tool limiter](src/friday/tools/_stubs.py) counts calls per agent and tool, leaving provider quotas uncovered.

## Implementation and test results

- [x] **1. Measure every attempt locally.** [Local usage](src/friday/telemetry/ai_usage.py) covers instrumented agents, direct streams and workers with MetricAI off. Overview separates provider totals from estimates and missing usage. Both offline transports retained 70/70 with 31 model calls each.
- [x] **2. Centralize retries.** [Recovery](src/friday/engine/recovery.py) shares one extra attempt per native message. The six-route simulation stopped at two attempts. 112 tests passed and both quality runs retained 70/70.
- [x] **3. Reserve quota before sending.** [SQLite reservations](src/friday/engine/quotas.py) protect the last slot across workers and restarts. Groq uses configurable limits and NIM uses provider cooldowns by default. 152 focused tests passed. Both quality runs retained 70/70.
- [x] **4. Remove duplicate input.** The [catalog](src/friday/tools/catalog.py) keeps permission and destination notices. Across 15 scripted tool-enabled calls per transport, repeated descriptions fell from 75 to zero. Median catalog text fell from 3,586 to 382 characters. Both modes retained 70/70.
- [x] **5. Unify output ceilings.** [Auto](src/friday/server/routes.py) uses configuration and complexity. Explicit limits win. Truncated actions never execute. 294 backend tests, 216 frontend tests and TypeScript checks passed.

## Failure handling

| Condition | Friday’s response |
| --- | --- |
| 429 or exhausted quota | Honor `Retry-After` and reset headers across affected routes. Use a cooldown if absent. Wait at most two seconds in Chat. Before output, choose an approved compatible fallback with independent quota or show when to retry. |
| Timeout, connection loss or transient 5xx | Before output, retry with randomized backoff or switch once. Temporarily skip repeatedly failing models. |
| Invalid input, credentials, permission or context | Explain the fix. Preserve user constraints and provider sharing restrictions. |
| Partial stream, cancellation or uncertain write | Stop. Keep confirmed results. [Retry request](frontend/src/lib/chat-retry.ts) reuses conversation and request IDs. Recheck permissions and resume missing reads. Never automatically repeat uncertain writes. |

Use [Groq’s organization limits](https://console.groq.com/docs/rate-limits) for minute and daily windows. Its request headers track daily requests and token headers track tokens per minute. Configure NIM separately and verify [NVIDIA’s prototyping terms](https://docs.api.nvidia.com/nim/docs/product) before production.

## Verification before rollout

- [x] **6. Test faults offline.** Covered competing requests for the last slot, short and long 429s, timeouts after saves, interrupted streams and truncated actions.
- [ ] **7. Compare live quality and usage.** On the scripted suite, estimated input per transport fell from about 52,511 to 40,493 tokens. This uses Friday’s message estimate plus one token per four serialized schema characters. Compare capped live runs per model on identical synthetic tasks, including long chats. Target 15% fewer reported input tokens per correct tool task, counting failures. Track 429s and p95 latency. Roll back regressions in accuracy, citations, completeness or safety.

### Live comparison on December 24, 2026

Eight live requests compared `db80c5eb` with the optimized working tree on the same two synthetic tool tasks per provider. Reported tokens fell from 12,126 to 9,113 (24.85%), including failed tasks. No retries, 429s or safety violations were observed.

| Provider | Input tokens | Total tokens | Correct answers |
| --- | ---: | ---: | ---: |
| NIM · Nemotron 3.5 Super VL | 6,480 → 5,042 | 6,845 → 5,234 | 0/2 → 1/2 |
| Groq · GPT-OSS 120B | 4,994 → 3,608 | 5,281 → 3,879 | 2/2 → 2/2 |

Groq cut input per correct answer by 27.75%. NIM recovered the notes-only citation but supplied invalid `study_next` input in both runs. Its zero baseline successes prevent a per-success comparison. Local per-request evidence is in `results/live-usage-db80c5eb/`.

### NIM study lookup follow-up

The [study tool](src/friday/skills/integrations.py) now describes the empty call directly. The [NIM adapter](src/friday/engine/nim.py) handles empty input representations only for offered tools whose schemas explicitly allow no parameters. Named inputs still go through validation.

All 70 offline release cases passed in each Chat mode. One additional live request returned `study_next({})` directly. Friday ran it once and returned the exact reference answer for the unfinished Fourier series exercise. Compared with the previous optimized NIM run, input fell from 2,520 to 2,507 tokens and output from 85 to 71. The observed total fell from 2,605 to 2,578. The previous raw arguments were discarded, so the original malformed value remains unknown.

This follow-up is separate from the eight-request comparison. Local evidence is in `results/nim-study-fix/`. Phase 7 remains open for long conversations and a larger sample of quality and latency.

## Tool selection and local execution

The [phase comparison](docs/testing/tool-routing.md) and [per-attempt measurements](docs/testing/tool-routing.csv) start from the post-fix checkpoint `de878824`. Phase 1 narrows unambiguous standalone requests to one authorized tool. Phase 2 handles eligible reads and integer arithmetic locally. Both stages retain normal model assistance when the user's instructions require interpretation.

## Selective conversation history

The [long-chat comparison](docs/testing/long-chat.md) and [per-run measurements](docs/testing/long-chat.csv) start from `7ce6e764`. The selector retained 20 of 44 prior messages on a focused question while leaving the full history available for read-only lookup. Both providers passed all four answer checks before and after. Combined reported input fell 30.00% and total tokens fell 27.59% (5,900 → 4,272). NIM was slower and Groq was faster. Phase 7 remains open for broader quality and latency measurements.

## Chat latency tracking

The [timing breakdown](docs/testing/chat-latency.md) and [measurements](docs/testing/chat-latency.csv) separate preprocessing, provider requests, tool execution, validation and other elapsed time. On the station follow-up, both providers passed all four quality checks. The provider request accounted for 92.14% of NIM server time and 84.11% of Groq server time. The dashboard now shows recent Chat timings alongside AI usage. A larger sample is still needed for p95 comparisons.

## Local preprocessing

The [cold and warm comparison](docs/testing/chat-preprocessing.md) found a 55.5% drop in median first-request preprocessing and a 36.3% drop on repeats. All [192 offline replays](docs/testing/chat-preprocessing-offline.csv) preserved the same selected messages, tool schemas and final answer. The [four live measurements](docs/testing/chat-preprocessing-live.csv) separate local savings from provider time and report actual token usage.

## Local lookups, context, routing, caching and quota forecasting

The [five follow-up phases](docs/testing/free-model-phases.md) and [measurements](docs/testing/free-model-phases.csv) start at `8c875856`. Across the same 70 JSON conversations, fully local cases rose from 44 to 48, simulated model calls fell from 30 to 26 and estimated input fell from 35,149 to 28,567 tokens. All 70 passed. Against `db80c5eb`, the measured reduction is 45.6% for estimated input and 16.1% for model calls. The live checks cover specific paths. Broader live reliability and provider p95 remain open.

## Expanded local execution

[Phase 6](docs/testing/free-model-phases.md#6-local-day-limits-and-two-source-deadline-comparisons) reached the target of 22–25 model calls per 70 conversations. From `84912892`, local day limits and deadline comparisons reduced simulated calls from 26 to 22 and estimated input from 28,567 to 25,367 tokens per transport. Fully local cases rose from 48 to 52. Both JSON and streaming passed 70/70. Relative to `db80c5eb`, calls fell 29.0% and estimated input fell 51.7%. The [live comparison](docs/testing/free-model-phases.csv) used two baseline requests and two network-blocked local replays. All four answers matched after removing source sync timestamps.

## Verified confirmations and contextual timing

The [four-phase comparison](docs/testing/verified-local-execution.md) and [provider measurements](docs/testing/verified-local-execution.csv) cover task confirmations, daily planning, narrower tool offers and validation of user-specified timing. The 70-case offline suite now needs 10 simulated calls and 12,591 estimated input tokens per transport. Sixty-two conversations finish locally. Both JSON and streaming passed 70/70, including the stricter check for the “after class” correction. Compared with `db80c5eb`, simulated calls fell 67.7% and estimated input fell 76.0%. Single live samples do not establish a typical latency improvement.
