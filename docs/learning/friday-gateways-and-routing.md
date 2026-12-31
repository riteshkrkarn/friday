# How Friday went from two AI gateways to seven and added Antigravity

**Engineering record · 24–25 December 2026 · [`db80c5eb` to `94d5b93b`](https://github.com/riteshkrkarn/friday/compare/db80c5eb...94d5b93b)**

At the start of this discussion, Groq was fast but had rate limits, and NVIDIA NIM was slower. We wanted enough capacity for everyday conversation, reasoning, hackathon research and job searches without buying more API credits. We also wanted to keep private email and connected workflows under Friday’s existing permissions.

We finished with **seven inference gateways and one separately invoked research agent**. Groq still answers first. Cloudflare, Vaaya, FreeModel, Nabh and Sarvam provide additional capacity under explicit limits. NVIDIA can check selected complex answers. Antigravity uses the signed-in Google AI Pro plan when the user requests public research.

| What changed | Evidence at the end of the work |
| --- | --- |
| Capacity | Four Groq models have separate daily request counters. Fourteen Cloudflare candidates share one 8,000-Neuron daily cap. |
| Context | In 18 matched live comparisons, compression reduced total tokens by 39.7%. Both modes passed the same 14 tasks. |
| Routing quality | FreeModel DeepSeek passed 8/8 public cases and now precedes Nabh, which passed 6/8. Sarvam remains manual. |
| Visibility | **Tools → Model quotas** shows balances, usage, reset times and compression estimates. Antigravity has a separate on-demand check. |
| Delivery | The push to `origin/main` contained 84 commits across 191 files. Local and remote heads matched at `94d5b93b`. The final combined workflow test was still pending. |

This is a historical snapshot of the [shipped profile](../../configs/friday/config.toml). Quotas, account balances, model availability and benchmark timings below describe that snapshot. They can change. The [commit index](#commit-index) includes the related work that was already underway in the working tree when we chose to commit all completed tasks.

**Contents** · [Starting decisions](#starting-decisions) · [Cloudflare](#cloudflare) · [Groq and the quota dashboard](#groq-and-the-quota-dashboard) · [Compression and verification](#compression-and-verification) · [Public gateways](#public-gateways) · [Antigravity](#antigravity) · [Final routing](#final-routing) · [Related work](#related-work) · [Validation and handoff](#validation-and-handoff) · [Commit index](#commit-index)

## Starting decisions

We first evaluated whether existing Google AI Pro and Kiro Pro subscriptions could support everyday conversations, public research and eventual outreach. Software development was outside this scope.

| Option considered | Decision and reason |
| --- | --- |
| Google AI Pro and Antigravity | Reserve it for explicit tasks through Google’s official CLI. We returned to this integration after evaluating the gateways. |
| Gemini Developer API | Removed from the plan because there were no developer API credits available. Friday requires no Gemini key for Antigravity. |
| Kiro Pro | Deferred. The proposed development workflow did not match the tasks we wanted Friday to handle. |
| Z.AI direct API | Excluded after reviewing the GLM-4.6 and GLM-4.7 price table. The free entry covered cache storage. Ordinary inference still carried a price. |
| Alibaba Cloud | Deferred because India was missing from the region choices during signup. This describes that signup attempt. |
| Student, developer and work-email offers | We looked for India-accessible free plans with useful models. The implemented budgets use the configured accounts. They assume no additional student or employer entitlement. |

**Why benchmarking became part of adding gateways.** The switch happened when we chose Cloudflare and asked to compare GPT-OSS 120B with the same model on Groq before integration. A free model could still miss a correction, call the wrong tool or consume most of a daily allowance. We used task accuracy, reasoning, native tool arguments, time to answer and resource use to decide which models should run automatically. We never established a universal numerical pass mark. A catalogue entry alone did not qualify a model for automatic use.

## Cloudflare

### Start with a controlled comparison

We confirmed the account was on Workers Free without paid overages. The inference token could report individual request cost but could not establish total account usage. We used the account ID and a Workers AI token from the ignored environment file. Starting with one model let us compare hosts while holding the model constant.

| Trial | Groq GPT-OSS 120B | Cloudflare GPT-OSS 120B |
| --- | ---: | ---: |
| Pilot answers correct | 9/10 | 9/10 |
| Pilot median completion | 0.461 s | 3.235 s |
| Long conversations with both turns correct | 7/10 | 7/10 |
| Median time to first visible text in long conversations | 0.44 s | 2.14 s |
| Multi-step workflows with both lookups and final answer correct | 2/10 | 5/10 |
| Targeted replay with structured evidence | 7/7 | 7/7 |
| Grounded outreach drafts in the replay | 0/2 | 1/2 |
| Long calendar follow-up in the replay | 1/1 | 1/1 |
| Median final generation in the replay | 1.01 s | 5.66 s |

Five Groq workflows had ended in tool errors. For the replay we supplied the prior synthetic lookups, removed callable tools from final generation, requested high reasoning effort and raised the output allowance to 3,072 tokens. Both hosts produced a response on all ten replays. The replay did not repeat failed lookups, verify actual reasoning effort or isolate which adjustment helped. The weak outreach results made human review important.

The three trials consumed **3,260.20 reported Neurons**. They used fictional records and performed no real email, calendar or job-application actions. See the [pilot, workflow and replay report](../testing/cloudflare-gpt-oss.md).

### Add all eligible models, then compare them

We first integrated GPT-OSS 120B for background tasks and Groq rate limits. We then expanded the model registry and picker to all 14 eligible text-chat candidates identified in the account catalogue. The catalogue had 54 models and 27 text-generation entries. Paid, separately gated and specialized entries were excluded from the common chat comparison.

The broader comparison made **143 attempts** on 24 December UTC, including 132 on Workers AI and 11 on Groq. Each model faced three factual cases and three reasoning cases. We checked native tool choice and exact arguments separately where supported. The tools were simulated. The table preserves the results from the local 14-model run so the figures remain available without its ignored files.

| Model on Workers AI unless marked Groq | Facts | Reasoning | Correct | Exact format | Native calls | Median completion | Neurons for six text cases |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Qwen3.8 27B | 3/3 | 2/3 | 5/6 | 5/6 | 2/2 | 14.18 s | 864.55 |
| Groq GPT-OSS 120B | 3/3 | 1/3 | 4/6 | 4/6 | 2/2 | 0.73 s | — |
| GPT-OSS 120B | 3/3 | 1/3 | 4/6 | 4/6 | 2/2 | 4.16 s | 241.56 |
| GPT-OSS 20B | 3/3 | 1/3 | 4/6 | 3/6 | 2/2 | 1.59 s | 102.64 |
| Mistral Small 3.1 24B | 3/3 | 0/3 | 3/6 | 0/6 | 2/2 | 1.01 s | 36.27 |
| Llama 3.3 70B FP8 Fast | 2/3 | 0/3 | 2/6 | 1/6 | 2/2 | 0.71 s | 57.81 |
| PhoneLLM Mini Alpha 2 | 2/3 | 0/3 | 2/6 | 1/6 | 1/2 | 0.85 s | 8.80 |
| Qwen2.5 Coder 32B | 2/3 | 0/3 | 2/6 | 1/6 | — | 1.19 s | 112.19 |
| Gemma SEA-LION v4 27B | 2/3 | 0/3 | 2/6 | 0/6 | — | 0.93 s | 39.64 |
| GLM-4.7 Flash | 2/3 | 0/3 | 2/6 | 0/6 | 2/2 | 7.76 s | 170.16 |
| Llama 4 Scout 17B | 2/3 | 0/3 | 2/6 | 0/6 | 2/2 | 9.14 s | 22.69† |
| Gemma 4 26B A4B | 2/3 | 0/3 | 2/6 | 0/6 | 2/2 | 10.39 s | 125.81 |
| Granite 4.0 H Micro | 1/3 | 0/3 | 1/6 | 1/6 | 0/2 | 1.34 s | 3.12 |
| Mistral 7B Instruct v0.2 LoRA | 1/3 | 0/3 | 1/6 | 0/6 | — | 2.72 s | 2.34 |
| Llama 3.2 11B Vision | — | — | Blocked | — | — | — | — |

† Two Scout requests timed out, so reported Neurons are incomplete. A dash means unmeasured or inapplicable. Llama 3.2 Vision required separate terms and received no score. The reviewed score accepts an unambiguous answer with different formatting. Exact format also requires the requested structure. The [model registry and comparison guide](../testing/cloudflare-models.md) lists every exact ID, rate and tool flag. The checked-in [preview script](../../scripts/benchmark_cloudflare.py) covers two screening cases and does not reproduce all 143 attempts.

**What the results changed**

- **Interactive overflow** uses Cloudflare GPT-OSS 120B after eligible Groq alternatives on a rate limit. Groq remained faster on the matched pilot.
- **Routine background jobs** moved to GPT-OSS 20B. It matched Cloudflare 120B on reviewed answers and native calls while using about 58% fewer Neurons on the six common text cases.
- **Complex background reasoning** uses Qwen3.8 27B when the original instruction signals constrained reasoning. It was the only model to find the optimal job plan. Its six-case cost and latency ruled it out for routine work.
- **Quick Capture** uses Mistral Small 3.1 24B for field extraction. It answered all three factual cases but added formatting. Friday validates the returned fields and can fall back to local extraction.
- **Stream handling** now converts numeric text fragments to strings, including zero. Four models emitted digits in `17:30` as integers. This exposed a reader bug that could lose digits. We committed the production fix separately from routing.
- **Output allowance matters.** No model solved the schedule at the original limit. Both Cloudflare GPT-OSS sizes and Groq 120B solved it in a separate 3,072-token check. We kept those reruns out of the original scores.

**Budget reconciliation.** The wider run began with 3,350.31 Neurons accounted for. Workers AI reported 2,579.50 more. Friday held another 1,183.59 for one access denial, two timeouts and four incomplete streams. The local counter ended at **7,113.40 of 8,000**, leaving 886.60 that UTC day. The starting balance already included earlier activity. Adding the pilot total to this ending balance would count earlier work twice.

## Groq and the quota dashboard

### Verify the counters before using them

Using one Groq credential, we sent four short synthetic requests within three seconds. All returned HTTP 200. The calls used 199 tokens combined. Each response advertised 100 requests per day, but the first showed 40 left and the other three each showed 99. That established separate daily request counters for the four tested models in this organization. We did not exhaust each minute or daily token limit.

| Groq model | Requests left in the check | Tokens per minute | Role |
| --- | ---: | ---: | --- |
| GPT-OSS 120B | 40 | 8,000 | Primary Chat |
| GPT-OSS 20B | 99 | 8,000 | Tool-capable alternative |
| Qwen3.8 27B | 99 | 8,000 | Tool-capable alternative |
| ALLaM 2 7B | 99 | 6,000 | Text-only fallback |

Friday enabled `per_model = true`, model-specific cooldowns, response-header forecasts and a reserve of one request per minute for interactive Chat. The configured defaults are 10 requests per minute, 100 per day and 200,000 tokens per day per model. ALLaM’s inherited requests-per-minute and daily token ceilings are local safeguards. Multiple API keys in one organization do not create new buckets.

### How much work fits in a day?

The [Groq simulation](../testing/groq-quotas.md) filled each model independently with successful calls 65 seconds apart. Each row is a different workload with a fresh ledger.

| Input + actual output per call | Output reserved | Three tool-capable models | All four for plain text |
| --- | ---: | ---: | ---: |
| 1,000 + 300 tokens | 2,048 | 300 calls | 400 calls |
| 2,000 + 500 tokens | 2,048 | 237 calls | 316 calls |
| 2,000 + 500 tokens | 500 | 240 calls | 320 calls |

One user request can require a model to choose a tool, interpret its result and check an answer. **A model call is not a completed user task.** A burst of long prompts can hit a minute limit while daily capacity remains. Simultaneous background research can deplete Cloudflare. Private requests have fewer eligible gateways. Those are realistic reasons for a limit even in a single-user setup.

The dashboard answers this more reliably than a combined daily estimate. Tokens, requests, Neurons, rupees and subscription percentages have different units and reset windows.

### Make the limits visible

We added **Tools → Model quotas**, also reachable from Overview. While visible, the page reads [`GET /v1/quotas`](../../src/friday/server/quota_status.py) every 15 seconds. It uses local accounting and the cached catalogue without spending inference credits. Later work added public-gateway balances, compression and a separate manual Antigravity check.

- Search or expand a model to inspect its usage, remaining allowance, cooldown and reset timing. Times appear in the device’s time zone. Unknown NVIDIA limits stay unknown.
- Friday reserves estimated input and maximum output before sending. When usage arrives, the ledger replaces the estimate with reported consumption. Missing final usage can leave a hold. A large request may be declined even if the displayed balance is positive.
- The profile’s `quotas.db` persists across restarts and is shared by processes using that profile. Resetting telemetry does not clear it. Deleting the database or changing account labels can lose enforcement history. Other applications can consume the same provider allowance.
- **Overview → AI usage** reports observed attempts, including failed requests and retries. This helps explain why the number of billed or attempted calls can exceed visible messages.

See the [quota ledger](../../src/friday/engine/quotas.py), [credit rules](../../src/friday/engine/credit_budget.py) and [dashboard](../../frontend/src/pages/QuotasPage.tsx).

## Compression and verification

### Six stages of token-aware conversation compression

The goal was to reduce repeated input while retaining corrections, permissions and source evidence. Native Chat now prepares a temporary view for each model call. The stored conversation stays intact. The selector runs locally without a separate summarization API.

| Phase | Commit | Change |
| --- | --- | --- |
| 1 | `fccbb152` | Estimate the message and tool-schema cost for the selected model. Reserve room for output before choosing history. |
| 2 | `0fd3fcfc` | Protect the current question, decisions and corrections. Recover relevant parts of long earlier replies and preserve references. |
| 3 | `4aa4f244` | Keep successful search and file evidence available for the current run. Recheck permission before returning another excerpt. |
| 4 | `0c68eac4` | Refit the prompt on each route change using context limits, remaining tokens and the Cloudflare allowance. |
| 5 | `72565ea4` | Show estimated full and prepared input, savings and excerpt lookups by gateway and model over 24 hours. |
| 6 | `cbaaaf6a` | Add a repeatable offline comparison and regression tests for evidence, permissions, receipts and budget boundaries. |

The current request, permission decisions and action receipts take priority over a soft size target. Compressed user history disables writes. A known hard limit can stop the request locally. A model can ask for omitted material, which may add a step. Local text matching can still miss indirect references. Only numeric compression data goes into local usage records, and that comparison stays out of the optional external exporter.

### Offline baseline and live results

The [offline comparison](../testing/context-compression.md) used the quota dashboard commit `3fe8367f` as its baseline. That version already shortened some history. Across **15 cases and 17 simulated steps**, estimated input fell from **32,600 to 24,804 tokens**, a saving of **23.9%**. The number of checked details present in the final prompt rose from **28/37 to 37/37**. Four cases grew because the selector retained more user instructions. This test measured evidence retention.

The [live comparison](../testing/context-live.md) paired full transcripts with compressed prompts on six synthetic tasks per gateway. We sent 36 final-answer requests. All completed normally. Search observations were replayed with callable tools disabled.

| Gateway and model | Total tokens, full → compressed | Saved | Passed, full → compressed | Median seconds, full → compressed |
| --- | ---: | ---: | ---: | ---: |
| Groq GPT-OSS 120B | 12,367 → 7,531 | 39.1% | 4/6 → 4/6 | 0.711 → 0.618 |
| Cloudflare GPT-OSS 120B | 12,460 → 7,560 | 39.3% | 4/6 → 4/6 | 2.041 → 2.981 |
| NVIDIA Nemotron 3.5 Super VL 120B | 13,105 → 7,795 | 40.5% | 6/6 → 6/6 | 3.122 → 3.403 |
| **All pairs** | **37,932 → 22,886** | **39.7%** | **14/18 → 14/18** | **2.041 → 2.272** |

Input fell 46.2% while output increased from 4,113 to 4,690 tokens. Total usage dropped by **15,046 tokens**. Cloudflare consumption fell from 442.71 to 296.22 Neurons, down 33.1%. All 18 pairs saved tokens. Only nine finished faster. The two benchmarks have different baselines, so their savings cannot be added. [Raw measurements](../testing/context-live.csv) · [Interactive comparison](../testing/context-live.html)

### Why NVIDIA became a selective reviewer

Both GPT-OSS hosts recommended an outdated meeting point and dropped an eligible hackathon with either prompt size. NVIDIA correctly handled both. The evidence was still in the compressed prompts. This result motivated a second opinion for selected tasks while preserving Groq’s responsiveness on ordinary turns.

[The verifier](../../src/friday/agents/verification.py) checks eligible drafts for complex reasoning, conflicting updates, constrained choices or eligibility. It gets one tool-free request with up to 1,024 output tokens and 12 seconds within the remaining deadline. A correction must quote supporting evidence. When the reviewer is unavailable, uncertain, malformed or out of time, Friday retains the draft. JSON and the final streaming event expose `passed`, `corrected`, `uncertain` or `unavailable` when a check runs.

The reviewer can see the draft, retained user turns and eligible web evidence. Those turns could contain personal information. Friday skips private tool outputs, action receipts, injected personal memory, caller-supplied system messages, background jobs, alternate manual selections and NVIDIA’s own drafts. The six-case benchmark compared individual models. It did not measure the accuracy of the final two-model workflow.

## Public gateways

### Vaaya

We returned to the original goal of adding capacity in India. All four Vaaya free models responded to initial checks with the configured key. We reused the Cloudflare chat transport, added exact model IDs, rotated eligible fallbacks and exposed the shared allowance in the picker and dashboard.

| Model | Friday ID |
| --- | --- |
| GPT-OSS 120B | `vaaya/openai/gpt-oss-120b:free` |
| DeepSeek V4.1 Flash | `vaaya/deepseek/deepseek-v4.1-flash:free` |
| Gemma 4 26B A4B | `vaaya/google/gemma-4-26b-a4b-it:free` |
| GPT-OSS 20B | `vaaya/openai/gpt-oss-20b:free` |

The privacy review flagged metadata and a scrubbed prefix of the first user message in [Vaaya’s policy](https://vaaya.ai/privacy). We therefore restricted the route to short, standalone public questions and built the outgoing request from approved text. All four models draw from one pool. Switching models cannot replenish it.

### Sarvam, Nabh and FreeModel

We added a shared credit ledger, three adapters, model labels, balance reporting and tests for reservations, restart recovery and manual access. Sarvam’s ₹100 was a one-time grant, so the user chose **manual selection only**. FreeModel listed six candidates. GPT-6 Luna was under maintenance and excluded from the nine-model comparison. The other five, Nabh GPT-OSS 20B and three Sarvam models formed the test group.

The [public Chat benchmark](../testing/public-chat.md) compared those nine models with Groq on eight synthetic cases each. Two tested facts, three tested reasoning and three tested whether the model proposed a valid search or correctly abstained. The run made **80 requests** and executed no live tools. Every model returned usage. **66/80** responses passed strict scoring.

| Gateway | Model | Facts | Reasoning | Tools | Strict | Median seconds | Usage across eight cases |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Sarvam | DeepSeek V4.1 Flash 1214 | 2/2 | 3/3 | 3/3 | 8/8 | 2.312 | ₹0.083336 |
| FreeModel | DeepSeek V4.1 Flash 1017 | 2/2 | 3/3 | 3/3 | 8/8 | 3.410 | 3,043 plan tokens |
| FreeModel | GPT-6.2 Astra | 2/2 | 3/3 | 3/3 | 8/8 | 3.520 | 7,260 plan tokens |
| Groq | GPT-OSS 120B | 2/2 | 2/3 | 3/3 | 7/8 | 1.192 | 3,217 raw tokens |
| Sarvam | Qwen 3.8 27B | 2/2 | 2/3 | 3/3 | 7/8 | 2.929 | ₹0.430756 |
| FreeModel | Claude Haiku 5.5 | 2/2 | 3/3 | 2/3 | 7/8 | 4.221 | 24,536 plan tokens |
| FreeModel | GLM-5.3 Flash | 2/2 | 2/3 | 3/3 | 7/8 | 5.551 | 2,815 plan tokens |
| Nabh | GPT-OSS 20B | 2/2 | 2/3 | 2/3 | 6/8 | 2.856 | ₹0.13 |
| FreeModel | Grok 4.7 | 2/2 | 1/3 | 2/3 | 5/8 | 12.443 | 9,478 plan tokens |
| Sarvam | Sarvam 105B | 1/2 | 0/3 | 2/3 | 3/8 | 2.099 | ₹0.088900 |

Nine misses hit a length limit, three included unwanted prose and two missed a required search. Each case ran once per model. Provider labels identify the endpoints tested. This experiment did not independently establish which models the gateways served behind those labels.

**Why FreeModel DeepSeek moved ahead of Nabh.** It passed both cases Nabh missed. Nabh was faster and remained available for short requests. Astra matched DeepSeek’s strict score but used about 2.39 times as many estimated plan tokens in this comparison. We left Astra manual, along with Haiku, Grok and GLM. The routing fix prevents recent latency from overturning the chosen public-gateway order.

| Gateway | Benchmark consumption | Remaining estimate immediately afterward |
| --- | ---: | ---: |
| Groq 120B | 8 calls and 3,217 tokens | 24 daily requests and 169,588 rolling-day tokens |
| Nabh | ₹0.13 | ₹49.84 in the calendar month |
| FreeModel | 40,927 raw tokens and 47,132 weighted plan tokens | 948,342 plan tokens in the local window |
| Sarvam | ₹0.602992 | ₹99.351863 of the lifetime cap |

Earlier Sarvam checks used an estimated ₹0.045145. The cumulative estimate was **₹0.648137**, below the separate ₹1 testing ceiling. The permanent manual cap stayed ₹100. These balances refer to the end of that run. [Per-case scores](../testing/public-chat.csv) · [Interactive report](../testing/public-chat.html) · [Benchmark runner](../../scripts/benchmark_public_chat.py)

### Privacy boundary shared by the four gateways

Vaaya, FreeModel, Nabh and Sarvam accept only eligible standalone public Chat requests, including on manual selection. The [public-question filter](../../src/friday/engine/vaaya_privacy.py) checks a short English request for sensitive content and disallowed actions. It excludes prior turns, email, personal memory, connected workflows, projects, custom prompts and background jobs. The permitted tool path is a validated public web search with eligible results. Arbitrary URLs and connected tools are excluded.

The filter is conservative and cannot recognize every personal detail. Keep private information out of these requests. A public search for upcoming hackathons and a search through a personal inbox for invitations take different routes.

## Antigravity

After reaching seven gateways, we reconsidered the value of adding more. The remaining subscription had a different use. Friday could delegate a discrete public research assignment through Google’s [official headless CLI](https://antigravity.google/docs/cli/headless/). We kept it outside automatic routing, under the [delegation guidance](https://antigravity.google/docs/faq/) reviewed during implementation.

### How to use it

1. On the machine running Friday, sign in once through `agy` and confirm `agy usage` works. The installed CLI during the check was version `1.5.17`.
2. In Chat, select **Antigravity** or type `/agy Find upcoming student hackathons in India`. The longer `/antigravity` command works too.
3. Ask one self-contained public question at a time. The final answer appears in Chat. **Stop** cancels the run. The desktop app can remain closed.
4. Open **Tools → Model quotas → Check Antigravity** to request the current plan windows and local reset times. Normal dashboard polling does not start the CLI.

### How the integration works

- The [Chat client](../../frontend/src/lib/antigravity.ts) sends a single question to `POST /api/antigravity/research`. The [server](../../src/friday/server/antigravity.py) checks the local client, host, origin, explicit Friday header and public-question rules. Existing server authentication still applies.
- The CLI runs with `--no-server` in a temporary directory, using one JSON input event on standard input. Friday omits its API keys, transcript, project context, attachments and connected results. Delegated messages remain in local chat history but are omitted from later ordinary model requests.
- Friday asks the agent to use public search. It disables slash expansion and sets explicit denies for commands, file access, direct URL operations and MCP. The CLI’s startup list included additional tools, so the integration relies on those permission settings and Google’s runtime. The search instruction alone is not a sandbox.
- The session sets `useG1Credits` to `false` to disable [AI credit overages](https://antigravity.google/docs/plans/?tab=cli). Friday uses no Gemini Developer API key, extracts no Google credentials and does not retry through another gateway.
- One operation runs at a time per server process. Research has a 90-second CLI timeout and a 120-second server deadline. The on-demand `GET /api/antigravity/usage` runs `agy usage --json` with a 45-second deadline. Friday returns the final answer or quota windows and suppresses raw CLI diagnostics.

### Live checks

The first public lookup returned the correct title of RFC 9110 with a source. A second lookup through Friday returned the correct RFC 9112 title and a link in **24.3 seconds**. The quota check took **9.4 seconds** and returned both five-hour and weekly windows. Two small lookups do not predict how many longer research assignments will fit.

## Final routing

### Where a request goes

| Request | Behavior in the standard profile |
| --- | --- |
| Ordinary conversation | Start with Groq GPT-OSS 120B. Eligible deterministic lookups may finish locally. |
| Groq rate limit before output | Prefer available tool-capable Groq siblings, then Cloudflare GPT-OSS 120B. Eligible public overflow follows. ALLaM is text-only. NVIDIA remains available for eligible recovery. |
| Other recoverable Groq failure | Skip Cloudflare’s rate-limit-only route. For public questions, consider public overflow before NVIDIA. |
| Public overflow | Choose an eligible Vaaya model, then FreeModel DeepSeek V4.1 Flash 1017, then Nabh GPT-OSS 20B. |
| Email, connected accounts or private context | Keep the four public-only gateways and Antigravity out of the request. Existing authorized local or cloud workflows apply. |
| Routine work, constrained background reasoning or Quick Capture | Choose Cloudflare GPT-OSS 20B, Qwen3.8 27B or Mistral Small 3.1 24B respectively. Unavailable task models can give way to the routine route and then the primary. |
| Complex eligible draft | NVIDIA Nemotron 3.5 Super VL 120B can review it. The profile also lists Nemotron 3.5 Lightning 30B for ordinary recovery. |
| Explicit model or agent choice | Honor the selection and its restrictions. Sarvam always requires manual choice. Antigravity accepts only explicit public research. |

These are **candidate priorities**. The [router](../../src/friday/engine/multi.py) can skip local quota refusals, unavailable providers and cooldowns without making a network call. Real provider failures share a single network recovery attempt. A successful fallback can serve later steps in the same message. Once output starts, Friday does not replay the stream. An outage therefore does not imply that Friday calls every provider in sequence.

### Limits and setup at the shipping commit

The table lists variable names only. Credentials belong in the ignored server environment file. Keep one persistent profile for the ledger.

| Service | Local controls or observed plan windows | Setup |
| --- | --- | --- |
| Groq | Per-model limits above, rolling minute and day, reconciled with provider headers | `GROQ_API_KEY` |
| Cloudflare Workers AI | Shared 8,000 Neurons per UTC day, resetting at 05:30 IST. This left a 2,000-Neuron margin against the 10,000 daily allowance discussed during setup. | `CLOUDFLARE_ACCOUNT_ID` and `CLOUDFLAREAI_API_KEY`. `CLOUDFLARE_API_TOKEN` takes precedence if present. |
| NVIDIA NIM | Usage and cooldowns. No verified account-wide daily balance was available. | `NIM_API_KEY` |
| Vaaya | Shared 200,000 tokens per day at midnight IST and 30 requests per rolling minute | `VAAYA_API_KEY` |
| FreeModel | 1,000,000 weighted plan tokens per rolling 30 days, 30 requests and 400,000 tokens per minute, three concurrent requests | `FREEMODEL_API_KEY` |
| Nabh | ₹50 per calendar month IST, five requests per minute, 500 per rolling day | `NABH_API_KEY` |
| Sarvam | ₹100 lifetime across models, 50 requests per minute, manual only | `SARVAM_API_KEY` |
| Google Antigravity | Five-hour and weekly plan windows observed, checked on demand. Separate from gateway credits. | Signed-in local `agy` CLI |

**Maintenance notes.** The FreeModel allowance needed a dashboard claim every 30 days when integrated. Friday uses conservative Astra weights of four plan tokens per input token and 20 per output token, including reasoning. Lower provider-reported balances can further restrict FreeModel and Nabh. The shipped [price guard](../../src/friday/engine/credit_budget.py) pauses Sarvam 105B and DeepSeek Flash 1214 on 1 January 2027 IST until introductory rates are reviewed. The code leaves Qwen’s separate rate in place.

The full [picker catalogue](../../frontend/src/lib/model-catalogue.ts) includes additional NVIDIA entries. Availability in the picker and automatic selection are separate decisions. The [setup guide](../../README.md) covers keys, profile selection and startup.

## Related work

When the working tree included completed changes outside the gateway discussion, the decision was to group **all completed work** by task. The following work therefore accompanied the integrations in the same push. Some of it began independently of this conversation.

| Area | What changed | Supporting records |
| --- | --- | --- |
| Tool selection and local lookups | Narrowed tool offers to the authorized operation, recovered skipped reads and answered eligible deadline lookups from the local index. A two-source comparison could use Gmail and Notion evidence with citations. | [Tool routing](../testing/tool-routing.md) · [Optimization checkpoints](../testing/free-model-phases.md) |
| Long conversations | Selected relevant prior turns, preserved original references, handled topic changes and recovered indirect corrections. A train example caught a missing change from the kiosk to the blue clock. | [Long chats](../testing/long-chat.md) · [Topic switches](../testing/history-switches.md) · [Corrections](../testing/indirect-corrections.md) |
| Latency and provider recovery | Measured local stages and provider queue, prompt and generation times. Deferred unnecessary imports, ranked eligible fallbacks from observed latency and failures, forecast shortfalls and shared retry limits across SDK paths. | [Stage timings](../testing/chat-latency.md) · [Preprocessing](../testing/chat-preprocessing.md) · [Provider timing](../testing/request-latency.md) |
| Calculator and simple replies | Cached up to 64 short integer expressions per calculator instance. Simple acknowledgements and verified task confirmations could avoid another model request. Permission checks still run. | [Local execution](../testing/verified-local-execution.md) |
| Planning | Interpreted explicit daily session limits, full days off and single-session revisions locally. Preserved timing constraints on follow-ups. An empty calendar alone does not imply a day off. | [Planning and holdout tests](../testing/local-planning.md) |
| Task writes | Added local title-only creation, unique named lookup and verified completion. Request identity, versions and receipts protect against duplicate writes. Ambiguous titles require clarification. | [Creation](../testing/local-task-creation.md) · [Lookup](../testing/local-task-lookup.md) · [Completion](../testing/local-task-completion.md) |
| Prompt size | Separated optional product help from runtime rules. Shortened standalone naming and delivery prompts while preserving permission checks. Creative naming still uses a model. | [Selective instructions](../testing/selective-system-instructions.md) · [Naming](../testing/lightweight-creative-prompts.md) |
| Delivery results | Added trusted read-only delivery bindings, validated fresh snapshots and enforced network permissions for host-named tools. The model can choose the tool, then Friday can render the verified location locally. No live carrier account was added. | [Structured delivery comparison](../testing/verified-structured-responses.md) |
| Metering and model discovery | Bound MetricAI opt-in and credentials to the same workspace. Preserved NVIDIA’s public pricing IDs and deployment metadata. Isolated local model discovery and tested safe streaming errors. | [MetricAI integration](../../metricai-integration.md) · [Counting walkthrough](../../metricai-walkthrough.md) |
| Documentation and manual testing | Added testing steps, an everyday feedback log, UI lessons, an architecture guide and a walkthrough of a Chat request. | [Manual tests](../../MANUAL_TESTING.md) · [Feedback](../../TESTING_FEEDBACK.md) · [UI fixes](chat-ui-fixes.md) · [Architecture](friday-agent-architecture.md) · [Chat walkthrough](friday-chat-walkthrough.md) |

The synthetic 70-conversation suite illustrates why reducing unnecessary model calls mattered alongside adding capacity. The [earlier checkpoint](../testing/free-model-phases.md) recorded 43 fully local conversations and 31 simulated calls at `db80c5eb`. The [structured delivery checkpoint](../testing/verified-structured-responses.md) recorded 68 fully local conversations and two simulated calls, with all 70 passing. The later fixture supported a trusted structured connector. These figures describe a selected test suite and do not establish what fraction of everyday requests will be local.

## Validation and handoff

### What was verified before the push

| Check | Recorded result |
| --- | --- |
| Antigravity backend coverage | 21 offline checks passed, covering isolated invocation, privacy, local access, missing CLI, failure handling, quotas, concurrency and cancellation. |
| Broader backend regression run | 425 checks passed across routing, provider budgets, compression, verification, API behavior and authentication. Together with the new checks, 446 passed. |
| Chat and quota interface | 53 tests passed. The TypeScript check and production web build succeeded after fixing a test’s browser-target incompatibility. |
| Server integration | A full-server check with a mocked CLI rejected missing authentication and a private inbox request. An authenticated public request reached the adapter. |
| Antigravity live path | Two synthetic public standards questions and a plan check succeeded. No personal email or application was sent. |
| Delivery to GitHub | Four Antigravity commits followed 80 earlier commits. We pushed to [Friday’s main branch](https://github.com/riteshkrkarn/friday/tree/94d5b93b811373a7ebe4793fd1e5792bee60472a) and checked that the remote head matched the local head. The working tree was clean at that checkpoint. |

### What remains to test

The conversation ended after the push and before a combined test of all seven gateways and the delegated agent. The following checklist records proposed acceptance checks. None of these boxes represents a new live run for this document.

- [ ] **Recovery order.** Simulate a full Groq bucket and an actual 429 separately. Check sibling selection, Cloudflare eligibility, the shared retry allowance and the absence of stream replay.
- [ ] **Privacy boundaries.** Compare a public hackathon query with an inbox lookup, project chat and prior-turn follow-up. Inspect which providers receive each synthetic request. Confirm manual selection cannot bypass restrictions.
- [ ] **Credit enforcement.** Use isolated ledgers near the Cloudflare, Vaaya, FreeModel, Nabh and Sarvam limits. Test concurrent holds, missing usage, restarts and reset boundaries. Keep the real profile’s history intact.
- [ ] **Evidence and verification.** Replay the corrected meeting location and the complete hackathon shortlist through the combined route. Check supported corrections, timeouts and reviewer unavailability.
- [ ] **User experience.** Verify the route label, the Stop button, reset times and dashboard balances in the running app. Confirm that checking quotas does not invoke research.
- [ ] **Realistic capacity.** Measure a representative day of interactive Chat and scheduled work before deciding whether another gateway is worthwhile. Count completed tasks, fallbacks, waiting time and failed requests separately.

### Reproduction without consuming credits

From the repository root with Friday’s Python environment installed, these commands exercise local comparisons or print benchmark previews. The two previews omit the live `--run` flag.

```powershell
$env:FRIDAY_RUN_CLOUD_TESTS = "0"
.\.venv\Scripts\python.exe -m tests.release.context_benchmark
.\.venv\Scripts\python.exe -m scripts.benchmark_cloudflare
.\.venv\Scripts\python.exe -m scripts.benchmark_public_chat
.\.venv\Scripts\python.exe -m pytest -q tests/server/test_antigravity.py tests/engine/test_quotas.py tests/release/test_context_benchmark.py
```

The [live comparison runner](../../scripts/benchmark_context_live.py) and gateway benchmarks consume credentials and allowance when invoked in live mode. Recheck the provider balances and the active Friday profile before a live run. The ₹1 Sarvam testing ceiling included the previous checks.

## Commit index

The [complete comparison](https://github.com/riteshkrkarn/friday/compare/db80c5eb...94d5b93b) contains 21,028 additions and 463 deletions. The index follows Git history from oldest to newest. Rows group successive commits by topic. Dates follow the repository’s commit dates, which can differ from a benchmark’s UTC date.

| Order | Date | Changes | Commits |
| ---: | --- | --- | --- |
| 1 | 24 Dec | Provider budgets, recovery, usage records and NIM fixes | [`de878824`](https://github.com/riteshkrkarn/friday/commit/de87882449b543e613d7033ec43398d16277aed2) |
| 2–3 | 24 Dec | Authorized tool selection, local answers and skipped-read recovery | [`a21e8cbd`](https://github.com/riteshkrkarn/friday/commit/a21e8cbd8026220878c36b2ebf42bebee1e25b08) · [`7ce6e764`](https://github.com/riteshkrkarn/friday/commit/7ce6e764d25e0ba82cb5c6efcb539ba73b91ec9a) |
| 4–5 | 24–25 Dec | Long-chat selection and indirect corrections | [`dec93c41`](https://github.com/riteshkrkarn/friday/commit/dec93c417c620545d82de4431e7d7c5870f5fc9a) · [`fb37925b`](https://github.com/riteshkrkarn/friday/commit/fb37925b09fd5cccf68ab53267503215442a6211) |
| 6–7 | 25 Dec | Chat stage measurements and faster preprocessing | [`0dffc03e`](https://github.com/riteshkrkarn/friday/commit/0dffc03edb5e68146ad28795330a51f28a283d8e) · [`8c875856`](https://github.com/riteshkrkarn/friday/commit/8c875856c26d29394feb312506ce9f3683dacf55) |
| 8–12 | 25 Dec | Local deadlines, adaptive history, fallback ranking, calculation cache and quota forecasts | [`6140ae73`](https://github.com/riteshkrkarn/friday/commit/6140ae73469db46f7fea358f6400dba10665e2c9) · [`e32420e9`](https://github.com/riteshkrkarn/friday/commit/e32420e9b9f3489791e722b5a5323e89d243436e) · [`d8657fdb`](https://github.com/riteshkrkarn/friday/commit/d8657fdbcfd6fbb5e32ccc0e92d32ccd7223b34b) · [`d77f788e`](https://github.com/riteshkrkarn/friday/commit/d77f788e4e1b697d7602edc488a7aeee1c6d529d) · [`84912892`](https://github.com/riteshkrkarn/friday/commit/84912892a9b96f11645f2461f2b332a5d895a0ac) |
| 13–16 | 25 Dec | Manual testing, cross-source deadlines, session limits and shared retry controls | [`6af723f7`](https://github.com/riteshkrkarn/friday/commit/6af723f7e8004789fba63170efe2cf61f9bff524) · [`6a733724`](https://github.com/riteshkrkarn/friday/commit/6a73372493a0c2ea5f78a867b714aad10aad5853) · [`b676a9df`](https://github.com/riteshkrkarn/friday/commit/b676a9dfbb5f2710eb8e438f40e182f68f681f1a) · [`e82c0796`](https://github.com/riteshkrkarn/friday/commit/e82c0796500ce1b4dc67f4f9cea0021a30a339e4) |
| 17–18 | 25 Dec | Workspace-scoped MetricAI and NVIDIA deployment attribution | [`4dc274d0`](https://github.com/riteshkrkarn/friday/commit/4dc274d09d12174d55bcc7a110525d79750cddd6) · [`312964bf`](https://github.com/riteshkrkarn/friday/commit/312964bf4e7cdb65e87e23b1c3171437548527b3) |
| 19–20 | 25 Dec | Budgeted Cloudflare GPT-OSS integration and Chat identification | [`b1ef1e1c`](https://github.com/riteshkrkarn/friday/commit/b1ef1e1c237feff8521d44a289fd78d3efa850e2) · [`c01fe3e5`](https://github.com/riteshkrkarn/friday/commit/c01fe3e51efbd31d4c4267d8629f4020d35ec540) |
| 21–23 | 25 Dec | Local execution benchmarks, GPT-OSS comparisons and discovery isolation | [`58010886`](https://github.com/riteshkrkarn/friday/commit/58010886fe210ab9992be9a946d3e71603c8e3db) · [`2dc98e2e`](https://github.com/riteshkrkarn/friday/commit/2dc98e2ec06d4bcc012f7ddae4606f4144214b10) · [`cae4f11b`](https://github.com/riteshkrkarn/friday/commit/cae4f11b21b9e22e7c0147972c1d003aaec36996) |
| 24–27 | 25 Dec | Fourteen Cloudflare candidates, picker labels, benchmark runner and numeric stream fix | [`6bb62335`](https://github.com/riteshkrkarn/friday/commit/6bb623353aef7c779822e804041d5390934674ba) · [`0c5d7b34`](https://github.com/riteshkrkarn/friday/commit/0c5d7b346bb18297d03d6bf6b8c9bf66d90734e7) · [`bba57bb3`](https://github.com/riteshkrkarn/friday/commit/bba57bb38c985bb53b64d2feb852dd78d4995f55) · [`cb582e35`](https://github.com/riteshkrkarn/friday/commit/cb582e359de56b3f0c8ae638364ae880f67e23ba) |
| 28–29 | 25 Dec | Verified task confirmations and daily capacity interpretation | [`e7ac8ca3`](https://github.com/riteshkrkarn/friday/commit/e7ac8ca3297ff5c8347bad5b886547590fe91b6d) · [`1c9c8d50`](https://github.com/riteshkrkarn/friday/commit/1c9c8d502d3b7879473204c5dfcd2c06ccd5b4ee) |
| 30 | 25 Dec | Task-specific background routing with Groq first for Chat | [`43e432d9`](https://github.com/riteshkrkarn/friday/commit/43e432d9fc5e4acd74255195749cd885087d283e) |
| 31–33 | 25 Dec | Smaller tool offers, verified planning revisions and provider timings | [`8de0f8bd`](https://github.com/riteshkrkarn/friday/commit/8de0f8bd1dc1b6c17cb4d3326934d7f7e5c2a714) · [`c69614ec`](https://github.com/riteshkrkarn/friday/commit/c69614ecea1e151253d8a960ff16a933b6af77d4) · [`3c35d69c`](https://github.com/riteshkrkarn/friday/commit/3c35d69ceab623b26fce37e45d43be7c01d24952) |
| 34–35 | 25 Dec | Chat UI and agent architecture guides | [`1cb326dc`](https://github.com/riteshkrkarn/friday/commit/1cb326dcc74ece20638464a1de41422362d73c2c) · [`5e4dbde8`](https://github.com/riteshkrkarn/friday/commit/5e4dbde89c9791a5658c227a030f48eb77e07890) |
| 36 | 25 Dec | Separate Groq model budgets and limit recovery | [`e561edee`](https://github.com/riteshkrkarn/friday/commit/e561edee145064992e819d4c0c4042876767237e) |
| 37 | 25 Dec | Verified local task creation | [`16bd00e8`](https://github.com/riteshkrkarn/friday/commit/16bd00e8921a9afc8a7e245485f38ea02ad64d6a) |
| 38 | 25 Dec | First quota dashboard for Groq, Cloudflare and NVIDIA | [`3fe8367f`](https://github.com/riteshkrkarn/friday/commit/3fe8367f5075884bc6d4e0b94e5bac9a6c405469) |
| 39–42 | 25 Dec | Compression phases 1–4 covering budgets, decisions, evidence and fallback fitting | [`fccbb152`](https://github.com/riteshkrkarn/friday/commit/fccbb152ffe9fa14abe141e470377f9e5980b7b2) · [`0fd3fcfc`](https://github.com/riteshkrkarn/friday/commit/0fd3fcfce7157f7dea2657ce370629f4d6a3e71d) · [`4aa4f244`](https://github.com/riteshkrkarn/friday/commit/4aa4f244c52c3584d436ac8fd9acb5ae9a7de25f) · [`0c68eac4`](https://github.com/riteshkrkarn/friday/commit/0c68eac4630d48dc6c3381185fa175a2478e6091) |
| 43 | 25 Dec | Local day-off and single-session plan revisions | [`8d311284`](https://github.com/riteshkrkarn/friday/commit/8d311284d5bfecb36df7e66057f35dc7677fe942) |
| 44–45 | 25 Dec | Compression phases 5–6 covering visibility and the offline benchmark | [`72565ea4`](https://github.com/riteshkrkarn/friday/commit/72565ea4fe9829622a6d9bf5840998efa6e15ace) · [`cbaaaf6a`](https://github.com/riteshkrkarn/friday/commit/cbaaaf6a66be07f0b0913e1bc35db41792fd5392) |
| 46 | 25 Dec | Named task lookup before model-assisted completion | [`9137d5dd`](https://github.com/riteshkrkarn/friday/commit/9137d5dd92658ffefb11d4c7ce602c502d170aa8) |
| 47–48 | 25 Dec | Live compression results and selective NVIDIA review | [`1c677fbb`](https://github.com/riteshkrkarn/friday/commit/1c677fbbb509f8b7bff1534428a1011d3b0b0dcd) · [`f7a6042d`](https://github.com/riteshkrkarn/friday/commit/f7a6042df33fe6191022e1b737261ae3049d4a89) |
| 49 | 25 Dec | Verified local completion for named tasks | [`ae671855`](https://github.com/riteshkrkarn/friday/commit/ae6718554b3ec9f4ef706787d50f792b70a85909) |
| 50–51 | 25 Dec | MetricAI and Chat walkthroughs | [`e86390dc`](https://github.com/riteshkrkarn/friday/commit/e86390dca9ad73aee67b76f6eab637128aebc822) · [`70b32307`](https://github.com/riteshkrkarn/friday/commit/70b32307ad7b9747e3e440bd74ce5ab341b411ed) |
| 52–55 | 25 Dec | Selective runtime instructions and benchmark checkpoints | [`60527f15`](https://github.com/riteshkrkarn/friday/commit/60527f155ec3e8fdefb34b8800635601161cdf99) · [`46e80b33`](https://github.com/riteshkrkarn/friday/commit/46e80b33525baffee727b84556b3496bf8a1de86) · [`9df2bc8f`](https://github.com/riteshkrkarn/friday/commit/9df2bc8f69e4bdd7bb37db420fb70db9f64a9925) · [`68204a0c`](https://github.com/riteshkrkarn/friday/commit/68204a0cfd01deec3ff4e55f46f161cc765017c7) |
| 56–58 | 25 Dec | Standalone naming tests, shorter prompts and measurements | [`2dd035ed`](https://github.com/riteshkrkarn/friday/commit/2dd035ed33d20c00a8f98c9c9b8aa4c0f87b3cc8) · [`083ca6ca`](https://github.com/riteshkrkarn/friday/commit/083ca6ca231c7d3a054ac421d049ae8df26059d4) · [`e3c91c87`](https://github.com/riteshkrkarn/friday/commit/e3c91c877502c08c1ebcab8d0f9a37209cae606a) |
| 59 | 25 Dec | Trusted delivery snapshot validation | [`2e975911`](https://github.com/riteshkrkarn/friday/commit/2e975911890a29b11b48d63756357040f22e4641) |
| 60–65 | 25 Dec | Shared free-chat transport, Vaaya integration, guarded rotation, UI, tests and guide | [`dfa57e37`](https://github.com/riteshkrkarn/friday/commit/dfa57e37bf686f2cc4d68a056c3dd3b9ea23ffc0) · [`c4f44b62`](https://github.com/riteshkrkarn/friday/commit/c4f44b62918a55addb5c60d9c4c3b08641f82362) · [`e59996f8`](https://github.com/riteshkrkarn/friday/commit/e59996f88d6a7313990317ac3d54588056b4bb96) · [`b86c1dfa`](https://github.com/riteshkrkarn/friday/commit/b86c1dfa57f5e75e4ed8b02408996f3e4bb44a57) · [`b8d9d136`](https://github.com/riteshkrkarn/friday/commit/b8d9d136cfb8e84192cbcaef3e5bd749dc34a4ad) · [`cf2cace4`](https://github.com/riteshkrkarn/friday/commit/cf2cace4c896e17d447ddf4c4f3f74f58ed86f51) |
| 66–69 | 25 Dec | Local delivery answers, comparison tests, network permission checks and results | [`b7238b78`](https://github.com/riteshkrkarn/friday/commit/b7238b78e14f228ed414d742445b66942483ca5b) · [`6902a9cc`](https://github.com/riteshkrkarn/friday/commit/6902a9ccfcbb5b055a53002f66a810afe4e83a44) · [`20bb7d06`](https://github.com/riteshkrkarn/friday/commit/20bb7d06594b5305daa134eab23150c2053c370b) · [`8e782053`](https://github.com/riteshkrkarn/friday/commit/8e7820531d780abb283cc98d1e78f0905841dada) |
| 70–75 | 25 Dec | Persistent credits, three new adapters, manual restrictions, dashboard, tests and setup | [`0559d022`](https://github.com/riteshkrkarn/friday/commit/0559d022d85efbc616774e248511cbb04d5fb9c0) · [`02c9ba17`](https://github.com/riteshkrkarn/friday/commit/02c9ba17d8c3b95cf253b4b1b82ddf528ea7b774) · [`55fa1d7a`](https://github.com/riteshkrkarn/friday/commit/55fa1d7af61feaa121f86eefdae35d8fd5498ff4) · [`20953ac0`](https://github.com/riteshkrkarn/friday/commit/20953ac029c6134ca93cd7d0b59fdc68618b14cf) · [`d834abcf`](https://github.com/riteshkrkarn/friday/commit/d834abcf46fd84e847e900a698c37100caaa380a) · [`4b2daaec`](https://github.com/riteshkrkarn/friday/commit/4b2daaeccccbdd1b4831e229c30263b6a5c1d39d) |
| 76–77 | 25 Dec | Nine-model public comparison harness and published measurements | [`da71b796`](https://github.com/riteshkrkarn/friday/commit/da71b79636ead1d286b19150bb3f3f4517d36078) · [`808bd111`](https://github.com/riteshkrkarn/friday/commit/808bd11184a625affceff243893825658ab58d57) |
| 78–80 | 25 Dec | FreeModel DeepSeek priority, regression fix and routing guide | [`800c9c28`](https://github.com/riteshkrkarn/friday/commit/800c9c28f4705308c9e92be0410d846994512783) · [`f9b8d9d8`](https://github.com/riteshkrkarn/friday/commit/f9b8d9d854d9b01cf1ce53251513d21c7bc0766a) · [`dffd491c`](https://github.com/riteshkrkarn/friday/commit/dffd491c3b97785c4d5f093dee45294acbdc4e3b) |
| 81 | 25 Dec | Antigravity CLI integration, quota endpoint, client and backend tests | [`3cb4f93c`](https://github.com/riteshkrkarn/friday/commit/3cb4f93cb22dd780d8bf9c8dbedd007c06f3b351) |
| 82 | 25 Dec | Chat command, button, isolation and route display | [`b2078896`](https://github.com/riteshkrkarn/friday/commit/b207889618c9711c0569db9ce51900eeed150848) |
| 83 | 25 Dec | On-demand Google plan balances and reset times | [`6d197285`](https://github.com/riteshkrkarn/friday/commit/6d1972859e7dffea09c02dd4783544f1beb52f45) |
| 84 | 25 Dec | Antigravity setup, use and credit documentation | [`94d5b93b`](https://github.com/riteshkrkarn/friday/commit/94d5b93b811373a7ebe4793fd1e5792bee60472a) |
