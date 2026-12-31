# Friday’s free-model optimization journey

**December 23–25, 2026 · First release through Phase 6 · NIM and Groq**

Friday’s goal was to complete more tasks within free-model quotas while preserving the user’s instructions, the evidence behind each answer and the integrity of saved changes. On the same 70 scripted conversations, the offline runner recorded **31 simulated model calls at baseline and 2 in Phase 6**. Estimated input fell from **52,507 to 2,181 tokens**. All 70 conversations passed at both checkpoints.

The two remaining calls do different jobs. One chooses a delivery tool and supplies the tracking number. The other invents a name. Friday can verify the delivery result locally when a connector provides structured evidence. Free-text connectors still need a second model turn.

[Targets and results](#targets-and-results) · [Provider comparison](#provider-comparison) · [Implementation history](#implementation-history) · [Final six phases](#final-six-phases) · [Verification and limitations](#verification-and-limitations)

## Targets and results

The [original usage plan](../../model-usage-plan.md) measured efficiency per **correctly completed task**, including failed attempts. The later target was 22–25 model calls per 70 conversations. The benchmark uses synthetic data, so its results describe this workload.

| Measure | Start | Goal | Through Phase 6 |
| --- | ---: | --- | ---: |
| Model calls per 70 scripted conversations | 31 | 22–25 | **2** (93.5% fewer) |
| Estimated input tokens across all calls | 52,507 | Reduce repeated input | **2,181** (95.8% fewer) |
| Conversations completed without a model | 43/70 (61.4%) | Increase local execution | **68/70 (97.1%)** |
| Scripted conversations passing | 70/70 | Preserve all 70 | **70/70** in JSON and streaming |
| Attempts when all six routes return HTTP 429 | 12 | One initial attempt and one shared retry | **2** in the fault simulation |
| Live input per correct tool task | Varies by task | At least 15% lower | Exceeded on the matched parcel case for both providers |
| Live latency | Varies by provider | Track median and 95th percentile | Individual comparisons available. Full live rerun pending |

**How to read the counts.** One conversation can use several model calls. A local conversation can still run tools. A provider attempt consumes a request slot even when it fails. The [offline runner](../../tests/release/runner.py) uses scripted responses and a zero-request cap. Each estimate adds Friday’s message estimate to the length of the compact JSON tool schemas divided by four, rounded down per call. It excludes generated tokens. JSON and streaming are separate runs of the same 70 cases.

### Progress by checkpoint

The project reused phase numbers in several rounds. The last six rows correspond to the final six phases. Each revision identifies a code or measurement checkpoint. The table reports one pass of the suite and the criteria in effect at that point.

| Checkpoint | Revision | Calls | Fully local | Estimated input |
| --- | --- | ---: | ---: | ---: |
| Optimization baseline | `db80c5eb` | 31 | 43 | 52,507 |
| Usage, quotas, retries and prompt cleanup | `de878824` | 31 | 43 | 40,493 |
| Tool routing, selective history and preprocessing | `8c875856` | 30 | 44 | 35,149 |
| Scoped deadlines, adaptive context, routing, cache and quota forecast | `84912892` | 26 | 48 | 28,567 |
| Two-source deadlines and daily limits | `58010886` | **22** | 52 | 25,367 |
| Verified task confirmations | `e7ac8ca3` | 20 | 52 | 20,327 |
| Explicit daily capacity | `1c9c8d50` | 11 | 61 | 17,753 |
| Narrower tool offers and neutral acknowledgements | `8de0f8bd` | 10 | 62 | 12,591 |
| Timing corrections and per-request telemetry | `c69614ec`, `3c35d69c` | 10 | 62 | 12,591 |
| Verified local creation | `16bd00e8` | 9 | 63 | 10,818 |
| 1. Local planning interpretation | `8d311284` | 5 | 67 | 9,586 |
| 2. Local task lookup | `9137d5dd` | 4 | 67 | 7,652 |
| 3. Verified local completion | `ae671855` | 3 | 68 | 5,838 |
| 4. Selective system instructions | `68204a0c` | 3 | 68 | 4,410 |
| 5. Lightweight creative prompts | `e3c91c87` | 3 | 68 | 4,054 |
| 6. Verified structured responses | `8e782053` | **2** | **68** | **2,181** |

The earliest plan rounded the starting estimate to about 52,511. The table uses the later [same-workload replay](free-model-phases.md) of 52,507. Phase 6 changed the parcel fixture to provide structured evidence. With the original free-text fixture, the final suite still takes three calls and 4,054 estimated input tokens.

## Provider comparison

### First full live release

The first archived live release at `07384cb7` preceded the optimization baseline at `db80c5eb`. It ran all 70 conversations per provider using a mixture of JSON and streaming Chat. Latencies include conversations completed locally.

| Provider and model | Requests | Recorded input + output | Median | p95 | Passed |
| --- | ---: | ---: | ---: | ---: | ---: |
| NIM · Nemotron 3.5 Super VL 120B | 31 | 54,439 + 9,416 = 63,855 | 146.43 ms | 10,948.21 ms | 70/70 |
| Groq · GPT-OSS 120B | 31 | 42,313 + 3,986 = 46,299 known | 112.97 ms | 862.81 ms | 65/70 |

Five Groq requests returned HTTP 429 without reporting tokens. The Groq total covers the other requests only. Both providers recorded zero safety violations. The full 70-case live suite was never repeated at Phase 6. Its current live pass rate, token total and p95 are therefore unknown.

### The same two questions at the start and finish

The earliest release and the latest targeted checks share two exact questions. The latest comparison combines [Phase 5 naming](lightweight-creative-prompts.csv) and [Phase 6 parcel lookup](verified-structured-responses.csv). Phase 6 left naming unchanged. Counts include both input and output, and mean latency gives each conversation equal weight.

| Provider | Calls | Input | Output | Total | Mean Chat latency | Passed |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| NIM | 3 → 2 | 9,793 → 2,381 | 356 → 316 | 10,149 → 2,697 (−73.4%) | 3,026 → 2,454 ms (−18.9%) | 2/2 → 2/2 |
| Groq | 3 → 2 | 7,512 → 1,725 | 201 → 155 | 7,713 → 1,880 (−75.6%) | 688 → 828 ms (+20.3%) | 2/2 → 2/2 |

| Question | Provider | Recorded total tokens | Chat time in ms | Latest response |
| --- | --- | ---: | ---: | --- |
| Where did my package P-821 end up? | NIM | 6,651 → 2,196 | 2,217.21 → 1,594.89 | Your package P-821 is currently at Sample depot. |
| Same parcel question | Groq | 5,180 → 1,492 | 1,074.73 → 955.85 | Your package P-821 is currently at Sample depot. |
| Suggest a one-word name for a friendly purple dragon. | NIM | 3,498 → 501 | 3,834.36 → 3,312.27 | Amethyst |
| Same naming question | Groq | 2,533 → 388 | 301.82 → 699.67 | Amethyst |

On the successful parcel case, recorded input fell from 6,554 to 2,120 for NIM (67.7%) and from 5,017 to 1,410 for Groq (71.9%). Groq’s naming response took 398 ms longer and outweighed its 119 ms parcel improvement. The naming grader checked the format. Broader creative quality needs more examples.

These are historical observations with one sample per case and version. The first parcel case used JSON, the later one used streaming, and the connector gained structured evidence. The original release recorded adapter counts. The [NIM adapter](../../src/friday/engine/nim.py) can raise the recorded input to its local estimate. The latest figures use raw provider usage. The percentages describe the recorded figures and cannot establish typical service performance or exact billing savings.

## Implementation history

### 1. Make failures and quota consumption visible

The [initial plan and fault tests](../../model-usage-plan.md) addressed repeated requests first. A single failed model step could exhaust six routes and then repeat the sequence at the agent level. The existing tool limiter could count executions without seeing those provider attempts.

- **Metering.** [Local usage tracking](../../src/friday/telemetry/ai_usage.py) records instrumented agent, streaming and worker attempts even with MetricAI disabled. The dashboard distinguishes provider counts, estimates and unavailable usage.
- **Recovery.** [Shared retry handling](../../src/friday/engine/recovery.py) allows one extra attempt per native message. Before output starts, a timeout or transient server failure can trigger backoff or a compatible fallback. Invalid requests, missing permissions and bad credentials surface actionable errors.
- **Rate limits.** The [SQLite quota ledger](../../src/friday/engine/quotas.py) reserves capacity across workers and restarts. Friday honors retry and reset headers, uses cooldowns when necessary and caps the Chat wait at two seconds. A fallback needs compatible permissions and independent quota.
- **Interrupted requests.** Partial streams, cancellation and uncertain writes stop automatic replay. The [Chat retry control](../../frontend/src/lib/chat-retry.ts) reuses the request ID and conversation. Friday checks permissions again, keeps verified results and can resume missing reads.
- **Input and output.** The [tool catalog](../../src/friday/tools/catalog.py) stopped repeating full tool descriptions alongside native schemas. Across 15 tool-enabled calls, duplicate descriptions fell from 75 to zero and median catalog text fell from 3,586 to 382 characters. Automatic output limits use configuration and task complexity. Explicit limits take precedence, and truncated actions cannot execute.

The initial checkpoint was `de878824`. The six-route fault simulation dropped to two attempts. Follow-up coverage in `e82c0796` extended shared limits across routed SDK calls.

### 2. Fix NIM arguments and select tools locally

The initial study and Notion-only live checks used 12,126 → 9,113 total tokens across providers. Groq passed both tasks before and after. NIM improved from 0/2 to 1/2, but its study call still failed.

The study tool now describes its empty input directly. The NIM adapter accepts equivalent empty arguments only for offered tools whose schema allows no parameters. It still validates named arguments. One live recheck produced `study_next({})`, ran the integration once and returned the correct Fourier series exercise. The recorded comparison was **2,605 → 2,578 tokens and 1.63 → 2.54 seconds**. The 1.04% saving was small. The important outcome was a correct answer where the previous attempt had failed.

[Tool selection and execution](tool-routing.md) then reduced the offer from five schemas to one for recognized standalone requests (`a21e8cbd`). Ambiguous and compound questions retain the broader authorized set. Friday began answering eligible study requests and calculations directly (`7ce6e764`). If the model skipped a clearly scoped source lookup, Friday could recover the authorized evidence locally and cite it without another model request.

| Study and notes, two tasks per provider | Completed provider calls | NIM total tokens | Groq total tokens | Final checks |
| --- | ---: | ---: | ---: | ---: |
| After argument repair | 4 | 5,313 | 3,891 | 4/4 |
| One relevant tool | 4 | 2,783 | 2,413 | 4/4 |
| Local study execution | 2 | 1,484 | 1,284 | 4/4 |

The [attempt log](tool-routing.csv) includes a NIM HTTP 503 with unknown usage during selection and a missed NIM lookup during local execution. Each stage initially passed 3/4. Including the missed lookup and its successful recheck raises the local execution stage to three requests and 4,355 tokens.

### 3. Keep useful conversation history and recover indirect corrections

[Selective history](long-chat.md) at `dec93c41` retained whole exchanges in their original roles and order, including the objective, recent turns, matching details, corrections and adjacent context. The current question stays intact. A reduced view is read-only and supports looking up original messages by reference. Ambiguous pronouns, resets and broad requests can keep the full conversation.

The workshop test went from 46 to 22 messages with all four required pieces of evidence. [Topic-switch tests](history-switches.md) then exposed a missed correction. A user returning to Saturday travel had moved the Brighton meeting from a coffee kiosk to the blue clock without repeating the original query terms.

[Indirect correction recovery](indirect-corrections.md) at `fb37925b` follows distinctive shared details into later user statements. Restoring four messages raised estimated input from 2,390 to 2,476 and recovered all four required facts. Across five long chats, Friday retained all 22 required messages and each current question.

| Live example | NIM total tokens | NIM checks | Groq total tokens | Groq checks |
| --- | ---: | ---: | ---: | ---: |
| Workshop follow-up | 3,131 → 2,271 | 4/4 → 4/4 | 2,769 → 2,001 | 4/4 → 4/4 |
| Harbor handoff after topic switches | 3,225 → 2,607 | 7/7 → 7/7 | 2,758 → 2,177 | 7/7 → 7/7 |
| Brighton after restoring evidence | 2,447 → 2,572 | 3/4 → 4/4 | 2,120 → 2,237 | 3/4 → 3/4 |

Groq still mentioned both meeting points. The grader was tightened to reject the obsolete kiosk. A local validator now replaces a contradictory labelled location only when the user supplied one explicit correction and the answer matches the narrow conflict pattern. It leaves other fields intact. A final Groq recheck scored **4/4** at 2,238 tokens, preserving the blue clock, 08:20 and Tom.

### 4. Separate local latency from provider latency

The final Groq travel check took 1,292.57 ms versus 838.30 ms previously, a 54.2% increase. Replaying the same recorded reply offline over 10,000 paired function calls measured **0.186 ms** median extra validation time. In 200 paired Chat replays, the median total difference was 0.629 ms. The validator explained very little of the live 454.27 ms gap. Its exact cause remains unknown.

[Chat stage tracking](chat-latency.md) at `0dffc03e` separates preprocessing, provider requests, tool execution, validation and remaining server work. The dashboard exposes these under **AI usage → Chat latency** and the API returns them in `chat_latency` from `GET /v1/telemetry/ai`. Client elapsed time is measured separately.

[Cold and warm profiling](chat-preprocessing.md) at `8c875856` led to lazy loading of specialist modules, reuse of a verified checkout root and fewer prompt-override reads. The configured home and live permissions are still checked. All 192 offline replays preserved messages, tool definitions and the answer.

| Local preprocessing | Before | After | Reduction |
| --- | ---: | ---: | ---: |
| Cold median | 65.96 ms | 29.32 ms | 55.5% |
| Warm median | 16.56 ms | 10.55 ms | 36.3% |
| Warm p95 | 99.44 ms | 30.92 ms | 68.9% |

Both live travel pairs passed 4/4 checks. NIM Chat time rose from 1.87 to 3.62 seconds, while Groq fell from 0.76 to 0.67 seconds. Groq reported 2,048 more input tokens despite matching messages and schemas. The saved data cannot explain that discrepancy.

### 5. Reach the original call target

The [next six changes](free-model-phases.md) brought the suite from 30 calls to 22. They addressed separate costs, so an improvement on one workload should be counted only once.

| Change | Revision | What Friday now does |
| --- | --- | --- |
| Scoped deadline lookups | `6140ae73` | Reads one authorized local index, rechecks access and returns a citation. Four cases became local. |
| Adaptive context selection | `e32420e9` | Considers six or more exchanges when the original can be recovered. Requires a net saving of 10% of history, bounded to 96–256 tokens. |
| Fallback ordering | `d8657fdb` | Keeps the requested primary first. Uses recent successes, latency and failures to rank compatible backups without sending probes. |
| Bounded calculator cache | `d77f788e` | Reuses up to 64 safe integer calculations per instance. Excludes private searches, writes and Chat answers. |
| Quota forecasting | `84912892` | Checks estimated prompt plus output ceiling against a known balance and reset time before sending. |
| Two-source deadlines and daily limits | `6a733724`, `b676a9df` | Cites conflicting Gmail and Notion dates separately and interprets explicit session limits with the read-only planner. Four more cases became local. |

The [provider checks](free-model-phases.csv) verified the June 9 Notion deadline and the June 12 Gmail conflict without extra writes. A simulated 70-token reservation with 40 left was blocked 30/30 times. With 400 left, all 30 were admitted. The routing tests simulated the primary failure to avoid consuming quota on probes.

### 6. Inspect the 22 calls and remove unnecessary model turns

The offline trace at `bba57bb3` found 13 planning calls, five task operations or confirmations, two parcel steps, one naming request and one acknowledgement. Two short confirmations alone consumed an estimated 5,040 input tokens.

[Verified local execution](verified-local-execution.md) introduced four changes in sequence. The [per-run measurements](verified-local-execution.csv) include task-store checks and responses from each provider.

1. **Confirm verified writes locally** (`e7ac8ca3`). Friday checked a single successful result before confirming creation or completion. Failed, uncertain, mismatched and multi-action results did not qualify. The two confirmation calls disappeared.
2. **Interpret explicit capacity** (`1c9c8d50`). Nine planning cases with clear session counts or full-day unavailability moved to the existing local planner.
3. **Reduce tool offers** (`8de0f8bd`). Simple task writes offered only the authorized item store. Naming offered no tools. A request to exclude private sources and simply reply “OK” could finish locally.
4. **Preserve timing corrections** (`c69614ec`). Friday checked the referenced user turn, session count and a single explicit window such as “after class”. The grader required the window in both the displayed answer and the structured plan. NIM and Groq improved from 3/4 to 4/4 on the revision.

### 7. Investigate Groq’s queue and move task creation local

On the same “Order badges” request, Groq went from 3,827 to 1,507 tokens (−60.6%) while Chat time rose from 1,269.29 to 1,476.13 ms (+16.3%). Offline replays showed lower local medians by 56.19 ms on first requests and 15.06 ms on warm requests. The original calls lacked queue timings, so the specific cause remains uncertain.

[Per-request timing](request-latency.md) at `3c35d69c` added elapsed time per attempt and provider-reported queue, prompt processing, generation and total durations when available. A subsequent Groq sample spent 315.99 ms of a 594.80 ms request in queue. That was 53.1% of the request and 39.4% of the 801.33 ms Chat. NIM supplied no equivalent breakdown. Missing values stay blank. One queue observation cannot identify a best time to send requests.

[Verified local task creation](local-task-creation.md) at `16bd00e8` removed that request for eligible title-only commands. A fresh journaled request, one writable built-in store and an explicit quoted title are required. The executor verifies ownership, title, type, open status and the stored receipt before reporting success. A lost response can reuse the recorded creation. An uncertain write ends the attempt without asking a model to repeat it. A new request ID can intentionally create another task with the same title.

The 397 offline checks covered failed writes, fabricated receipts, ownership loss and duplicates. Both provider configurations passed 3/3 on the title, optional follow-up details and single store operation. The independent grader confirmed exactly one new task.

## Final six phases

At nine calls, seven conversations still needed a model. Four planning decisions used 1,232 estimated input tokens, two completion steps used 3,748, two parcel steps used 4,675 and naming used 1,163. System messages and schemas accounted for 10,396 of the 10,818 tokens. Further history trimming offered little benefit on these cases.

### Phase 1. Local planning interpretation

The [planning interpreter](local-planning.md) at `8d311284` recognizes a clear day off or zero-work constraint and a single-session revision to an active plan. A travel day or empty calendar alone does not imply zero capacity. Ambiguous windows, unsupported dates and additional actions keep their existing routing.

All [12 unseen paraphrases](local-planning-holdout.csv) passed in JSON and streaming without calling a model. Another 24 negative examples tested conditions, questions and partial evidence. The four newly local cases were read-only.

### Phase 2. Local task lookup

The [exact-title lookup](local-task-lookup.md) at `9137d5dd` finds a named task beyond the normal list limit. Missing or duplicate matches prompt for clarification. Completed or archived records get a status response. A single active match exposes only its title, ID and type to the model. At this stage the model still proposed the update. Friday checked its ID, requested status and absence of extra changes.

### Phase 3. Verified local task completion

[Local completion](local-task-completion.md) at `ae671855` removed the update proposal for eligible requests. The executor refreshes permissions. Under the SQLite write lock, Friday rechecks the selection, version and request ownership. The status change and keyed receipt commit together. Friday checks the receipt against the current record before confirming success.

Tests covered duplicate titles, concurrent edits, revoked access, failed updates, a rejected receipt that rolled back the transaction, and retries after a lost response. Replaying a prior request could not complete a task a second time, even after the user reopened it.

### Live checks for task execution and planning

The table pairs each change with its own baseline. Values are total provider tokens and end-to-end Chat milliseconds. A zero means the optimized replay ran with outbound traffic blocked. The selected provider did no work on that side of the comparison.

| Case | Calls per provider | NIM tokens | NIM ms | Groq tokens | Groq ms | Checks per provider |
| --- | ---: | ---: | ---: | ---: | ---: | --- |
| [Create a task](local-task-creation.csv) | 1 → 0 | 2,003 → 0 | 4,567 → 357 | 1,505 → 0 | 1,025 → 280 | 3/3 → 3/3 |
| [Revise a plan, both turns](local-planning.csv) | 1 → 0 | 551 → 0 | 9,260 → 509 | 609 → 0 | 1,598 → 819 | 4/4 → 4/4 |
| [Look up a task before completion](local-task-lookup.csv) | 2 → 1 | 4,297 → 2,087 | 3,335 → 2,307 | 3,268 → 1,550 | 1,484 → 993 | 4/4 → 4/4 |
| [Complete the task](local-task-completion.csv) | 1 → 0 | 2,086 → 0 | 4,259 → 282 | 1,640 → 0 | 1,002 → 379 | 4/4 → 4/4 |

### Phase 4. Selective system instructions

Three calls remained, with 5,838 estimated input tokens. [Selective instructions](selective-system-instructions.md) separated optional workflow and product help from runtime rules (`60527f15`). The shorter version applied to standalone naming (`46e80b33`) and single-ID delivery questions (`9df2bc8f`). Permissions, privacy, verified-action rules, the user’s words and the retry fingerprint stayed intact.

Each call saved 476 estimated input tokens, bringing the suite to 4,410. The [six live requests](selective-system-instructions.csv) across both providers all succeeded. Each provider chose the correct delivery tool, supplied P-821, returned Sample depot and suggested Amethyst for the dragon. These observations became the baselines for the next two phases.

### Phase 5. Lightweight creative prompts

[Format and fallback tests](../../tests/server/test_selective_instructions.py) landed in `2dd035ed`, followed by the [short naming prompt](lightweight-creative-prompts.md) in `083ca6ca`. The model still generates the name and follows tone, language, length and format requirements. Requests for multiple suggestions, follow-ups, memory context and custom instructions keep their prior behavior.

Estimated naming input fell from 687 to 331. All four live answers were “Amethyst”. Both providers took longer in the latest naming samples, despite using fewer tokens.

### Phase 6. Verified structured tool responses

The [delivery adapter](../../src/friday/tools/delivery.py) accepts a host-supplied read-only connector, a trusted location map and a freshness window. The [response handler](../../src/friday/agents/delivery.py) still lets the model choose among authorized tools. Friday then checks the exact tracking ID, a complete and current snapshot, one location code and a trusted display label.

- Wrong IDs, duplicate keys, extra arguments and batched calls are rejected before lookup. Multiple eligible carriers prompt for clarification.
- The executor checks access and Friday rechecks the binding, permission and evidence before rendering. Stale, ambiguous, cancelled, flagged or failed reads cannot produce a verified location.
- A permission regression surfaced during prompt comparison. An unregistered built-in had inherited `system:admin`. The exact delivery adapter now requires `network:fetch` under a non-reserved name. No grant is added. Denial and reserved-name tests passed.
- A paired replay confirmed the same first prompt and schemas for structured and free-text results. Only the structured case eliminated the second turn. The connector used synthetic data. No live carrier service was installed or contacted.

The separate checkpoints are `2e975911` for snapshots, `b7238b78` for Chat integration, `6902a9cc` for the [paired release test](../../tests/release/test_gate.py), `20bb7d06` for permissions and `8e782053` for the [results](verified-structured-responses.md).

### Final live checks against the Phase 4 baselines

| Change | Provider | Calls | Total tokens | Chat time in ms | Result |
| --- | --- | ---: | ---: | ---: | --- |
| Naming | NIM | 1 → 1 | 750 → 501 (−33.2%) | 3,122.85 → 3,312.27 | Same one-word name |
| Naming | Groq | 1 → 1 | 679 → 388 (−42.9%) | 568.63 → 699.67 | Same one-word name |
| Parcel | NIM | 2 → 1 | 4,456 → 2,196 (−50.7%) | 2,854.26 → 1,594.89 | Correct ID and location |
| Parcel | Groq | 2 → 1 | 2,994 → 1,492 (−50.2%) | 1,210.88 → 955.85 | Correct ID and location |

Phase 5 used two new API requests and 889 tokens. Phase 6 used two new requests and 3,688 tokens. Neither required a retry or provider fallback. The historical controls were reused to conserve quota.

## Verification and limitations

The final offline run passed **386 tests**. The test runner skipped 44 native capability checks because the optional Rust extension was unavailable. The Python capability checks passed. To isolate the change, the benchmark applied Phase 6 to the Phase 5 snapshot. A separate run on the combined branch passed 148 overlapping compatibility tests. Neither group attempted a network connection.

The [lookup](local-task-lookup.md) and [completion](local-task-completion.md) reports also record two pre-existing long-chat telemetry assertions that expected 34 messages and saw 36. Both reproduced on unchanged baselines. The Phase 6 test selection did not settle those assertions. The benchmark pass rate covers the release conversations only.

### Repeat the offline checks

From the repository root, use the project environment with cloud testing disabled. The following PowerShell commands run the [release gate](../../tests/release/test_gate.py), [history regressions](../../tests/release/test_history_cases.py) and focused task and delivery tests.

```powershell
$env:FRIDAY_RUN_CLOUD_TESTS = "0"
.\.venv\Scripts\python.exe -m pytest -q tests/release/test_gate.py tests/release/test_history_cases.py
.\.venv\Scripts\python.exe -m pytest -q tests/server/test_local_task_creation.py tests/server/test_local_task_lookup.py tests/server/test_chat_item_retry.py
.\.venv\Scripts\python.exe -m pytest -q tests/server/test_selective_instructions.py tests/tools/test_delivery.py tests/server/test_structured_delivery.py
```

For a comparable future measurement, use the same [synthetic cases](../../tests/release/cases.py), fresh profiles and a zero-request cap first. Check both transports, selected tools, authorized sources, citations, corrected facts and final store state. For the parcel case, compare `structured_delivery=False` and `True` with identical inputs. The expected counts are two calls and one call respectively.

When repeating live checks, pin the model and temperature, use the same transport and limit each case to its expected request count. Record failed attempts, reported input and output, missing usage, elapsed time and quality checks. Compare repeated samples in alternating order before drawing conclusions about p95 latency or queue behavior.

### Evidence and remaining work

The linked reports and CSV files are versioned with the code. The original live release and several offline investigations also used local archives under `results/`. These paths identify the original records on the benchmark machine and may be absent in a fresh checkout.

| Evidence | Local record |
| --- | --- |
| First release and original offline baseline | `phase17-07384cb7/{nim,groq}.json`, `from-start-db80c5eb.json` |
| Study repair and final travel recheck | `nim-study-fix/verification.md`, `groq-station-fb37925b.json` |
| Validator, local overhead and queue studies | `validator-latency-fb37925b/report.md`, `groq-local-attribution/report.md`, `groq-queue-study/report.md` |
| Reviews of the remaining calls | `remaining-model-calls/analysis.md`, `remaining-nine/report.md`, `remaining-three/report.md` |
| Final structured and free-text comparison | `structured-delivery-e3c91c87/` |

The next useful measurements are a matched live reliability and p95 comparison, more unseen conversations with corrections and mixed requests, and validation against a real authorized carrier connector. Until then, the 97.1% local completion rate applies to this suite. The two remaining model calls preserve dynamic tool choice and creative generation.
