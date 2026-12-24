# Chat preprocessing latency

On the [station follow-up](../../tests/release/history_cases.py), median local preprocessing fell by **36.63 ms on the first request** and **6.01 ms on repeat requests**. These measurements compare the previous implementation at `0dffc03e` with the optimized code in this commit. The workload has 50 prior messages, topic switches and a corrected meeting point.

## What changed

The cold profile showed ordinary Chat loading planning, research, verification and item follow-up code. Friday now imports those modules when it needs the corresponding workflow. The first specialist request can still pay that cost. The server continues to check permissions and available tools on every request.

The warm profile showed repeated searches for the project root and reads of the agent prompt. Friday now remembers a confirmed checkout root, resolves the configured home on each lookup and retries failed root discovery. The agent reads one prompt override per run, so editing it takes effect on the next run. Including the separate capability check, override lookups fell from four to two per replay. History selection, tool definitions, generation limits and validation stayed unchanged.

## Offline comparison

The [192 measurements](chat-preprocessing-offline.csv) come from six pairs of fresh Python processes on Windows. Each process started a new app with an isolated profile and sent one cold JSON request followed by 15 identical warm requests. The first version alternated by pair. Request 0 is cold. Startup and app construction precede the timer. Both versions had a separate setup run to populate Python bytecode caches. Profiling was disabled during measurement.

| Metric in milliseconds | Samples per version | Before | After | Reduction |
| --- | ---: | ---: | ---: | ---: |
| Cold preprocessing median | 6 | 65.955 | 29.324 | 55.5% |
| Warm preprocessing median | 90 | 16.558 | 10.548 | 36.3% |
| Warm preprocessing p95 | 90 | 99.441 | 30.920 | 68.9% |
| Cold client median | 6 | 88.806 | 49.297 | 44.5% |
| Warm client median | 90 | 22.176 | 16.612 | 25.1% |

Preprocessing ends at the mock engine boundary using the [Chat timer](chat-latency.md). The mock returned the same recorded Groq reply each time. All 192 requests had identical ordered message roles, text and tool schemas, 34 messages, an estimated 2,476 input tokens, all four evidence messages and the current question intact. Both validation checks ran. Every final answer matched exactly and passed all four quality checks. No external requests or billable tokens were used.

Five of six pairs improved on the first request. All six improved on warm median preprocessing. Background load varied, and some runs overlapped the offline regression suite. The warm p95 uses nearest rank across all 90 requests per version. Treat it as a description of this run, especially given the outliers. Six first requests are too few to estimate a reliable cold p95.

The isolated regression suite passed 450 tests before live testing, including the JSON and streaming Chat scenarios, specialist workflows, changed prompt overrides, home path checks, metering and quota limits.

## Live comparison

On December 24, 2026 UTC, each provider received one request per version from a fresh archive and profile. The [four measurements](chat-preprocessing-live.csv) used temperature zero, a 512-token ceiling, no personal memory and the same JSON question. Each request completed with HTTP 200. There were no retries, fallback calls, tools or rate limits. All four answers put the meeting under the blue clock at 08:20 and named Tom as the ticket holder without including the superseded time or the unrelated trip.

| Provider | Version | Preprocessing ms | Provider ms | Client ms | Input | Output | Total | Quality |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| NIM | Before | 137.521 | 1,682.427 | 1,865.63 | 2,422 | 97 | 2,519 | 4/4 |
| NIM | After | 160.565 | 3,416.098 | 3,618.63 | 2,422 | 223 | 2,645 | 4/4 |
| Groq | Before | 190.363 | 538.026 | 759.53 | 2,063 | 178 | 2,241 | 4/4 |
| Groq | After | 149.073 | 482.700 | 669.68 | 4,111 | 169 | 4,280 | 4/4 |

NIM used Nemotron 3.5 Super VL 120B. Local time rose 23.04 ms in this sample. The provider interval accounted for 1,733.67 ms of the 1,753.00 ms client increase. NIM reported 126 more completion tokens, with no change in input count.

Groq used GPT-OSS 120B. Local time fell 41.29 ms and client time fell 89.85 ms. Groq reported 2,048 more input tokens despite identical messages and tools. Each live row includes the SHA-256 digest of the ordered messages and tool definitions serialized with sorted JSON keys. All four digests matched.

To investigate the difference without spending more quota, both versions ran again through the real adapters with dummy keys and intercepted HTTP. The complete serialized request body matched byte for byte across versions for each adapter (10,599 bytes on Groq, 10,654 on NIM). The messages and tools also matched the live digests. The captured usage fields do not explain the Groq discrepancy, so the table retains its reported counts.

Provider-reported usage across the four calls was **11,685 tokens** (4,760 before and 6,925 after). The data shows no live token savings. These are single samples from fresh archives without prebuilt bytecode. They include first-use costs in the provider adapters and have a different boundary from the offline mock. Use the repeated offline runs to assess the local change. A single live pair cannot establish typical end-to-end performance.

## Reproduction

With the project environment active, run `python -m tests.release.preprocessing --warm 15` from a source checkout. The [offline harness](../../tests/release/preprocessing.py) prints one JSON array and uses a temporary profile. For the comparison, use the same harness in both checkouts, set `PYTHONHASHSEED=0`, run each once with `--warm 2` to prime bytecode, then start a new interpreter for each measured process. Alternate which version runs first.

For live measurements use the [capped long-chat runner](long-chat.md) with `--case station` in a fresh profile for each version. The comparison additionally hashed the outgoing messages and tool definitions in memory. The CSV stores only the digest and numeric or operational data.
