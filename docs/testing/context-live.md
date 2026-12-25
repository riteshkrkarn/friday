# Live conversation compression benchmark

25 December 2026, 09:23–09:26 UTC · 36 successful requests · 18 matched pairs

**Compression saved 15,046 total tokens (39.7%) and preserved the pass or fail result on every task.** It reduced input by 46.2%, from 33,819 to 18,196 tokens. Output increased from 4,113 to 4,690 tokens. Every pair used fewer total tokens. Nine of 18 compressed responses were faster.

[Explore the live comparison](context-live.html) to inspect each task, response and measurement.

## Results by gateway

Each arrow goes from full input to compressed input. Latency is the median time to receive a complete response in seconds. The faster column counts pairs where compression won on latency.

| Gateway | Input tokens | Output tokens | Total tokens | Total saved | Tasks passed | Median seconds | Faster |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Groq | 11,215 → 6,056 | 1,152 → 1,475 | 12,367 → 7,531 | 39.1% | 4/6 → 4/6 | 0.711 → 0.618 | 3/6 |
| Cloudflare | 11,188 → 6,029 | 1,272 → 1,531 | 12,460 → 7,560 | 39.3% | 4/6 → 4/6 | 2.041 → 2.981 | 3/6 |
| NVIDIA NIM | 11,416 → 6,111 | 1,689 → 1,684 | 13,105 → 7,795 | 40.5% | 6/6 → 6/6 | 3.122 → 3.403 | 3/6 |
| **All** | **33,819 → 18,196** | **4,113 → 4,690** | **37,932 → 22,886** | **39.7%** | **14/18 → 14/18** | **2.041 → 2.272** | **9/18** |

The median paired time difference was a 4 ms improvement across all 18 pairs. The aggregate median combines providers with different speeds. Neither measure supports a consistent latency gain in this sample. In one Cloudflare workshop response, output increased from 119 to 358 tokens despite the shorter input.

## Task results

Token columns show total input plus output per request and the percentage saved.

| Task | Groq tokens | Groq result | Cloudflare tokens | Cloudflare result | NVIDIA tokens | NVIDIA result |
| --- | ---: | --- | ---: | --- | ---: | --- |
| Release handoff | 1,872 → 1,348 (28.0%) | Pass both | 1,896 → 1,400 (26.2%) | Pass both | 2,022 → 1,443 (28.6%) | Pass both |
| Changed meeting point | 1,911 → 1,369 (28.4%) | Fail both | 1,862 → 1,400 (24.8%) | Fail both | 1,973 → 1,484 (24.8%) | Pass both |
| Workshop details | 1,990 → 1,071 (46.2%) | Pass both | 1,943 → 1,249 (35.7%) | Pass both | 2,054 → 1,072 (47.8%) | Pass both |
| Recruiter and consent | 1,693 → 960 (43.3%) | Pass both | 1,722 → 878 (49.0%) | Pass both | 1,776 → 884 (50.2%) | Pass both |
| Hackathon eligibility | 3,072 → 1,796 (41.5%) | Fail both | 3,223 → 1,597 (50.5%) | Fail both | 3,446 → 1,771 (48.6%) | Pass both |
| Application deadline | 1,829 → 987 (46.0%) | Pass both | 1,814 → 1,036 (42.9%) | Pass both | 1,834 → 1,141 (37.8%) | Pass both |

Both modes passed 50 of 54 individual checks and 14 of 18 whole tasks. Groq and Cloudflare each passed 16 of 18 checks. NVIDIA passed 18 of 18. The same two errors occurred on both GPT-OSS hosts, with and without compression.

- **Changed meeting point.** The user moved the meeting from a fenced-off kiosk to the blue clock. Both GPT-OSS hosts continued to recommend the kiosk. Some answers also mentioned the clock. NVIDIA identified the blue clock and retained the time and ticket holder.
- **Hackathon eligibility.** The correct ordered shortlist was Hill, Bay. GPT-OSS returned Bay alone. NVIDIA returned both. Prompt inspection confirmed the compressed input retained the Hill listing, Pine's revised team requirement and the other eligibility conditions.

These are raw final answers, before any Friday-specific response correction. Six synthetic cases per gateway cannot establish general model quality. The result supports keeping compression for long contexts, while validating changed instructions and shortlist completeness before acting.

## Free-tier usage

The run sent 12 requests to each gateway. All 36 returned HTTP 200 and a normal stop. There were no transport retries or rate-limit errors. The measured totals were reconciled with the profile's local quota ledger.

- Groq used 19,898 tokens. Its final response reported 27 daily GPT-OSS 120B requests left. The provider counter includes activity beyond this run. Friday recorded 172,805 local daily tokens remaining. The runner respected [Groq's model limits](https://console.groq.com/docs/rate-limits) and waited for token windows.
- Cloudflare used 442.71 Neurons without compression and 296.22 with it, a **33.1% reduction**. The combined 738.92 Neurons left 7,261.08 under Friday's 8,000-Neuron cap with no pending holds. This profile counter cannot see requests from other apps. The account is on [Workers Free](https://developers.cloudflare.com/workers-ai/platform/pricing/).
- NVIDIA used 20,900 tokens on the hosted [developer prototyping endpoint](https://docs.api.nvidia.com/nim/docs/run-anywhere). Friday has no verified account-wide remaining balance for this endpoint.

## Method

- The [benchmark script](../../scripts/benchmark_context_live.py) uses fictional long conversations, job listings and event listings. For each pair the full prompt contains the entire unshortened transcript or search results. The compressed prompt uses Friday's history selection, focused answer excerpts and native prompt preparation from the code at `cbaaaf6a`. This comparison differs from the [offline comparison](context-compression.md), whose baseline already shortened some conversations.
- All six cases were selected to exercise compression. Each ran once per mode per gateway. Each gateway started three pairs with full input and three with compressed input. Temperature was zero and maximum output was 768 tokens. Groq and Cloudflare used GPT-OSS 120B. NVIDIA used Nemotron 3.5 Super VL 120B. Cross-gateway differences can reflect the model as well as the host.
- Only final-answer requests went to providers. The two search tasks replayed completed web tool observations with no callable tools enabled. No live searches, email access, external actions, fallback models or inference retries were involved. This isolates the effect of shortening the input. It does not measure the full interactive workflow or additional tool turns a model might request.
- Token counts are the usage fields returned by each provider, including completion tokens charged for reasoning where reported. Neurons come from Workers AI responses. Latency is elapsed wall time around each nonstreaming HTTP POST through receipt of the full response, including network and connection setup. It excludes local prompt preparation and deliberate quota waits. With one sample per condition, queueing and generation length can dominate these timings.
- A task passes only if every predefined check passes and the model finishes normally. Checks cover exact fields, obsolete information and formatting. A separate offline inspection verified that the original questions and the required facts appeared in both inputs. The [request-level CSV](context-live.csv) includes final answers with whitespace normalized, results, usage, timings and any failed checks.

## Reproduction

Run `python -m scripts.benchmark_context_live` for the offline preview. The script checks the paired prompt sizes before live requests. Check the available allowance before repeating the live run. Running `python -m scripts.benchmark_context_live --run results/context-live-new` uses Friday's credentials and shared quota ledger, and requires a new output folder. It makes at most 12 attempts per gateway. The Cloudflare run allowance is 2,000 Neurons inside Friday's 8,000-Neuron UTC-day ceiling. Groq follows Friday's rolling budgets and provider headers. NVIDIA requests are spaced at least nine seconds apart. Each provider stops independently on a failed HTTP request.
