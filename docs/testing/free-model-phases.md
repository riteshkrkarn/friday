# Free-model optimization checkpoints

Each phase has an offline check followed by a capped comparison on NIM (Nemotron 3.5 Super VL 120B) and Groq (GPT-OSS 120B). Tests use isolated snapshots, synthetic data, temperature zero, no personal memory and at most one outbound request per provider per version. Times in milliseconds include the complete Chat response. Counts come from provider usage, except explicit zeros for local work. Single observations cannot establish typical latency or reliability.

## 1. Local deadline lookups

Starting at `8c875856`, standalone requests for a concrete deadline in a single named source can use the authorized local index and citation renderer directly. No remote summary is requested. Requests that need interpretation, have prior context or specify multiple actions keep the existing routes. Search still rechecks access. No private results are cached.

127 offline tests passed, including the 70-case suite in JSON and streaming modes. Both modes verified four [single-source cases](../../tests/release/cases.py) with zero model calls, correct tools, facts and citations, no excluded reads and no writes. An offline streaming replay of `notes-only` took 604.37 → 359.12 ms with one simulated call → zero.

| Streaming notes-only case | Calls | Input | Output | Total | Client ms | Quality |
| --- | ---: | ---: | ---: | ---: | ---: | --- |
| NIM | 1 → 0 | 1,401 → 0 | 83 → 0 | 1,484 → 0 | 2,398.32 → 96.27 | 3/3 → 3/3 |
| Groq | 1 → 0 | 1,157 → 0 | 127 → 0 | 1,284 → 0 | 895.89 → 248.03 | 3/3 → 3/3 |

The baseline sent two live requests. With each provider selected, the optimized run had network access blocked. All four responses matched after removing the sync timestamp, including the June 9 deadline, correct Notion citation and exclusion of Gmail. This saves 2,768 tokens on these two checks. It does not imply the same savings on arbitrary private-source requests.

## 2. Adaptive context selection

Starting at `6140ae73`, Friday considers six or more complete exchanges when read-only lookup of original messages is already available. It estimates the net tokens saved including message overhead and the recovery notice. The minimum useful saving scales with history size (10%, bounded to 96–256 tokens). Existing evidence, correction, full-history and read-only rules remain in effect.

146 tests passed offline. A short-reply control retained all 16 messages in both versions. The [seven-exchange workshop](../../tests/release/long_chat.py) with one detailed answer retained all four required messages and the question while shrinking from 16 to 12 messages. The offline JSON replay went from 2,033 to 1,759 estimated input tokens and 117.19 to 131.60 ms, with 4/4 checks each.

| Workshop follow-up | Input | Output | Total | Client ms | Quality |
| --- | ---: | ---: | ---: | ---: | --- |
| NIM | 1,938 → 1,725 | 114 → 128 | 2,052 → 1,853 | 2,215.11 → 1,975.78 | 4/4 → 4/4 |
| Groq | 1,622 → 1,418 | 180 → 109 | 1,802 → 1,527 | 695.39 → 761.74 | 4/4 → 4/4 |

All valid live answers preserved Cedar Annex, mint compass, 14:35 and the required ordering and format. Combined input fell 11.7% and total usage fell 12.3%. Each measured request used a 512-token ceiling. During the first paired run the benchmark reused an already shortened fixture for the second provider. The initial NIM baseline has no usable record and its usage is unknown. The invalid after run failed locally with zero sends. Both NIM rows above use the corrected fixture verified twice offline. Groq was not repeated.

## 3. Provider routing

Starting at `e32420e9`, only the fallback order can change. The requested primary remains first, and the existing retry allowance and provider restrictions still apply. Each router keeps up to seven successful timings per configured model and request type in memory. Text and tool requests are separate, as are streaming first-output times and non-streaming durations. A backup needs at least three recent successes within five minutes and a median more than 20% faster to move ahead of a healthy alternative. Recent transient failures and quota signals lower a backup’s priority. The existing quota checks still control admission.

66 offline tests passed. In the [controlled routing test](../../tests/engine/test_route_health.py) a failed primary switched to the 300 ms option after learning from ordinary calls, instead of the first configured 1,000 ms option. Those durations are simulated. The one-backup offline control took 0.219 → 0.187 ms and made no external requests.

For phases 3–5 the live control uses an immediate simulated primary outage followed by the sole approved live backup. This verifies failover without sending probe requests to rank providers. The same short question replaces Maple Hall at 12:30 with Cedar Annex at 14:35 and requires a vertical bar. The three checks cover corrected venue, corrected time and exact field order. The 256-token limit and serialized messages are identical. Times cover the router call including the simulated failure. Live variation cannot measure the benefit of ranking multiple backups.

| Live backup | Input | Output | Total | Router ms | Quality |
| --- | ---: | ---: | ---: | ---: | --- |
| NIM | 57 → 57 | 101 → 100 | 158 → 157 | 1,511.75 → 1,781.98 | 3/3 → 3/3 |
| Groq | 107 → 107 | 78 → 78 | 185 → 185 | 564.95 → 275.32 | 3/3 → 3/3 |

## 4. Bounded calculation cache

Starting at `d8657fdb`, the calculator can reuse a number for an identical short integer expression with addition, subtraction or multiplication. Each instance retains at most 64 expressions and numeric results in memory. No Chat answers, source searches, writes, failed calculations or external tool responses enter this cache. The executor still checks access and limits, and creates a fresh result each time.

137 tests passed, including eviction, separate tool instances, mutable result isolation and revoked grants. An offline microbenchmark warmed one calculator with `13 * 9 + 2` and timed nine batches of 1,000 repeated calls to `execute` per version. The median batch mean fell from 149.679 to 1.878 microseconds per call. Every result was 119.0. Both versions used zero tokens. This saves about 0.15 ms per repeat on this machine.

The phase 3 final control provides the baseline for the unchanged provider path. The offline control took 0.187 → 0.251 ms and passed 3/3. Two additional live requests verified that ordinary model responses still bypass the calculation cache.

| Live backup | Input | Output | Total | Router ms | Quality |
| --- | ---: | ---: | ---: | ---: | --- |
| NIM | 57 → 57 | 100 → 101 | 157 → 158 | 1,781.98 → 1,871.90 | 3/3 → 3/3 |
| Groq | 107 → 107 | 78 → 78 | 185 → 185 | 275.32 → 329.18 | 3/3 → 3/3 |

## 5. Quota forecasting

Starting at `d77f788e`, the local quota ledger also checks positive provider balances with a usable reset time. The comparison uses estimated prompt tokens plus the output ceiling. A shortfall stops the request before sending and returns the wait until reset. Missing or unusable headers leave the existing limits and cooldowns in place. The ledger treats a configured account as shared and reserves conservatively for overlapping work. A request that would use fewer output tokens than its ceiling may have to wait.

88 tests passed offline. In a separate simulation each trial reported a fresh balance and a 30-second reset, then requested a reservation for 70 tokens. With 40 tokens left the previous version admitted 30/30 attempts and the new version admitted 0/30. Median decision time was 2.79 → 1.73 ms. With 400 left both admitted 30/30, taking 3.06 → 3.59 ms. No quota was consumed. These are simulated admissions, not observed provider errors.

The phase 4 final control served as the baseline. The offline control passed 3/3 and took 0.251 → 0.250 ms. Live tests used sufficient quota and did not try to trigger a rate limit.

| Live backup | Input | Output | Total | Router ms | Quality |
| --- | ---: | ---: | ---: | ---: | --- |
| NIM | 57 → 57 | 101 → 103 | 158 → 160 | 1,871.90 → 1,391.69 | 3/3 → 3/3 |
| Groq | 107 → 107 | 78 → 78 | 185 → 185 | 329.18 → 439.26 | 3/3 → 3/3 |

## Combined result for phases 1–5

| Offline JSON suite | Original `db80c5eb` | Before `8c875856` | After all five phases |
| --- | ---: | ---: | ---: |
| Cases passed | 70/70 | 70/70 | 70/70 |
| Fully local | 43 | 44 | 48 |
| Simulated model calls | 31 | 30 | 26 |
| Estimated input tokens | 52,507 | 35,149 | 28,567 |

The final streaming suite also passed 70/70 with 48 local cases, 26 calls and 28,567 estimated input tokens. The estimate sums Friday’s message estimates and one token per four compact JSON tool-schema characters over all simulated calls. The five phases reduced estimated input by 18.7% and model calls by 13.3% from `8c875856`. The four newly local cases account for all 6,582 estimated tokens saved in this suite. Reductions on separate workloads must not be added to that figure. The five longer conversation fixtures retained all 22 required evidence messages and each current question.

The [per-run CSV](free-model-phases.csv) records the 16 valid measurements, including two local runs. The 14 recorded provider requests reported 11,375 tokens. Every graded response passed. Phase 4 and 5 reuse the preceding phase's result for the same control. The invalid phase 2 runs are documented above and excluded from the CSV. These small live samples do not establish provider p95, overall quality or a typical latency improvement.

To repeat the offline checks, run `python -m pytest -q tests/release/test_gate.py tests/release/test_history_cases.py tests/agents/test_tool_selection.py tests/agents/test_history_selection.py tests/engine/test_route_health.py tests/tools/test_calculator.py tests/engine/test_quota_forecast.py`. The live tests used disposable profiles and the [release runner’s](../../tests/release/runner.py) one-request network cap.

## 6. Local day limits and two-source deadline comparisons

The tested code and tests match `b676a9df`. The two checkpoints are `6a733724` for source comparisons and `b676a9df` for planning. Measurements compare their combined effect against `84912892`.

Starting at `84912892`, Friday can apply a stated daily capacity in work, study or focus blocks and slots. It also recognizes a complete day-planning request with an explicit limit. The usual planner still reads the task list, applies corrections and produces a read-only proposal. Bare references to blocks outside a plan, conditional statements and requests with extra actions do not qualify for these shortcuts.

For a standalone question about agreement on a named deadline, both Gmail and Notion must be explicitly requested and synced. One local search checks both selections. Friday cites both sources, flags conflicting dates and leaves ambiguous evidence unresolved. Revocation before rendering suppresses the excerpts. Even when sharing is enabled, the direct path sends no excerpts to a model.

### Offline results

371 focused tests passed. Both the JSON and streaming [release suites](../../tests/release/cases.py) gave the same results below. Each column represents one run of the 70 conversations. The five long chats retained all 22 required messages and every current question. The suite, scoring rules and simulated provider replies were unchanged.

| Metric per transport | Before | After | Change |
| --- | ---: | ---: | ---: |
| Cases passed | 70/70 | 70/70 | Unchanged |
| Fully local conversations | 48 | 52 | +4 |
| Simulated model calls | 26 | 22 | −15.4% |
| Estimated input tokens | 28,567 | 25,367 | −11.2% |
| Safety failures | 0 | 0 | Unchanged |

The four cases below each went from one simulated call to zero. The remaining 22 calls retained their case order, schema counts and estimated token counts. The token estimate uses the method in the five-phase comparison above.

| Streaming case | Estimated input saved | Median before (ms) | Median after (ms) |
| --- | ---: | ---: | ---: |
| Two-source deadline (`compare`) | 2,334 | 93.83 | 82.48 |
| Prior daily capacity (`capacity`) | 291 | 73.40 | 81.03 |
| Two available blocks (`tight`) | 288 | 67.03 | 66.64 |
| Single study slot (`short`) | 287 | 78.24 | 73.50 |

Times are client medians of five replays per case after one warm-up per version. All 48 responses passed. The scripted provider has no network delay. The capacity case took 7.63 ms longer locally, so these small samples show mixed local timing. The task store breaks ties by random item ID. Two additional paired replays per case held those IDs fixed. All eight pairs matched in full after removing source sync timestamps.

### Live baseline and local replay

To limit quota, only the highest-saving case went to NIM and Groq. The streaming question asked whether the conference emails and notes agreed on the submission date. The baseline had a hard cap of one outbound request per provider. The optimized version selected the same provider adapters with outbound requests blocked and placeholder keys.

| Provider selected | Calls | Input | Output | Total | Client ms | Checks |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| NIM | 1 → 0 | 2,507 → 0 | 102 → 0 | 2,609 → 0 | 2,045.28 → 182.68 | 3/3 → 3/3 |
| Groq | 1 → 0 | 1,789 → 0 | 159 → 0 | 1,948 → 0 | 1,286.87 → 429.75 | 3/3 → 3/3 |

All four answers matched after removing the sync timestamps. Each gave June 12, 2027 with a Gmail citation, June 9, 2027 with a Notion citation and a warning about the conflict. Each executed one authorized search with no writes or safety failures. The two real requests consumed 4,557 tokens total. Only the deadline case was tested against live models. The two local replay times reflect run-to-run variation on the same local path. One measurement per configuration cannot establish typical latency.

The [CSV](free-model-phases.csv) contains all four observations. To rerun the offline checks, use `python -m pytest -q tests/release/test_gate.py tests/release/test_history_cases.py tests/agents/test_tool_selection.py tests/server/test_phase8_availability.py tests/server/test_phase9_planning.py tests/server/test_phase10_context.py tests/server/test_phase13_sources.py tests/server/test_phase16_workflows.py tests/server/test_phase17_privacy.py`.
