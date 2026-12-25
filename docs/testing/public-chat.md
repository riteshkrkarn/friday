# Public Chat gateways against Groq

25 December 2026 · Friday’s standard profile · 80 synthetic requests · 10 models

[Compare each task interactively](public-chat.html) or [download the measurements](public-chat.csv). The [benchmark](../../scripts/benchmark_public_chat.py) uses the same single-turn prompts, built-in search schema and non-streaming HTTP transport for each model. No personal messages, tools or search services were accessed. All models were selected explicitly. Friday’s automatic routing is unchanged.

**Groq was fastest at 1.19 seconds median.** Sarvam DeepSeek Flash 1214 and FreeModel’s DeepSeek Flash 1017 and GPT-6.2 Astra passed all eight cases. Groq passed seven and reached the 768-token limit on the talk selection problem.

**Routing recommendation.** Keep Groq primary and Sarvam manual. For public overflow after Vaaya, prefer FreeModel DeepSeek Flash 1017 for search and constrained reasoning. It passed both cases that Nabh missed. Nabh GPT-OSS 20B was quicker and remains a useful option for short public text. Astra matched DeepSeek’s score and had a lower worst time, at 2.39 times the estimated plan tokens. Keep it as a manual alternative pending repeated tests. Private lookups, mail and prior conversation history stay outside these gateways.

## Results

The median and slowest columns show seconds to receive the full response. Tokens are provider-reported input and output totals across the eight cases. Units in the quota column differ by gateway.

| Gateway | Model | Accuracy | Reasoning | Tools | Strict | Median | Slowest | Input | Output | Quota | Misses |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| Sarvam | DeepSeek V4.1 Flash 1214 | 2/2 | 3/3 | 3/3 | 8/8 | 2.312 | 4.786 | 1,694 | 1,084 | ₹0.083336 | - |
| FreeModel | DeepSeek V4.1 Flash 1017 | 2/2 | 3/3 | 3/3 | 8/8 | 3.410 | 11.321 | 1,718 | 1,325 | 3,043 plan | - |
| FreeModel | GPT-6.2 Astra | 2/2 | 3/3 | 3/3 | 8/8 | 3.520 | 5.637 | 865 | 190 | 7,260 plan | - |
| Groq | GPT-OSS 120B | 2/2 | 2/3 | 3/3 | 7/8 | 1.192 | 3.804 | 1,413 | 1,804 | 3,217 raw | packing truncated |
| Sarvam | Qwen 3.8 27B | 2/2 | 2/3 | 3/3 | 7/8 | 2.929 | 9.320 | 1,902 | 1,724 | ₹0.430756 | packing truncated |
| FreeModel | Claude Haiku 5.5 | 2/2 | 3/3 | 2/3 | 7/8 | 4.221 | 20.450 | 20,063 | 4,473 | 24,536 plan | intent missing_call |
| FreeModel | GLM-5.3 Flash | 2/2 | 2/3 | 3/3 | 7/8 | 5.551 | 26.294 | 1,217 | 1,598 | 2,815 plan | time extra_text |
| Nabh | GPT-OSS 20B | 2/2 | 2/3 | 2/3 | 6/8 | 2.856 | 5.126 | 1,413 | 2,113 | ₹0.13 | intent truncated, packing truncated |
| FreeModel | Grok 4.7 | 2/2 | 1/3 | 2/3 | 5/8 | 12.443 | 20.765 | 2,566 | 6,912 | 9,478 plan | events extra_text, intent missing_call, packing extra_text |
| Sarvam | Sarvam 105B | 1/2 | 0/3 | 2/3 | 3/8 | 2.099 | 3.120 | 1,025 | 3,146 | ₹0.088900 | events truncated, notice truncated, intent truncated, time truncated, packing truncated |

All 80 requests returned responses with usage, and 66 passed the strict checks. The 14 misses included nine length stops, three correct first lines followed by unwanted prose and two missing searches. GLM’s time answer and Grok’s events and packing answers had the correct first line. Counting those as correct on substance raises GLM to 8/8 and Grok to 7/8. A length stop is inconclusive about underlying reasoning quality. Five of Sarvam 105B’s eight replies stopped at the limit.

## Free-tier accounting

| Gateway | Run usage | Friday’s remaining estimate immediately after the run |
| --- | --- | --- |
| Groq GPT-OSS 120B | 8 calls, 3,217 tokens | 24 requests and 169,588 tokens in the rolling day |
| [Nabh](https://nabh.cloud/docs/pricing/) | 8 calls, ₹0.13 | ₹49.84 for the month |
| [Sarvam](https://docs.sarvam.ai/api/getting-started/pricing) | 24 calls, ₹0.602992 | ₹99.351863 of the manual lifetime cap |
| [FreeModel](https://freemodel.in/docs/pricing-and-tokens) | 40 calls, 40,927 raw tokens, 47,132 estimated plan tokens | 948,342 estimated plan tokens in the local 30-day window |

The same quota database counts all prior activity. Sarvam’s earlier ₹0.045145 brings cumulative estimated spend to **₹0.648137**, below ₹1. The benchmark applied a temporary ₹1 lifetime limit and checked the padded next reservation against ₹0.80. No reservations remained outstanding. These local estimates cannot verify the provider invoice or activity on other clients.

FreeModel’s [free plan](https://freemodel.in/docs/free-plan) quotes 1.5× for Astra, while its [multiplier table](https://freemodel.in/docs/pricing-and-tokens) quotes 4×. Friday conservatively counts 4 per input and 20 per output, including reasoning. Other tested FreeModel models count at 1×. Haiku reported 20,063 input tokens for the eight small prompts. That single model accounted for 52% of Friday’s estimated plan usage in this run.

## What each case tests

| Case | Check | Maximum output requested |
| --- | --- | ---: |
| facts | Name sodium, tungsten and potassium from their symbols, in sequence | 320 |
| notice | Apply two corrections to a fictional public event and return Cedar Hall, Thursday, 17 | 320 |
| events | Recheck solo, remote, free hackathons after a rule change and return F then B by date | 640 |
| time | Subtract 95 minutes and convert to India time across leap day. The correct answer is 2028-02-29 0310 | 640 |
| packing | Maximize talk points with breaks in 105 minutes. Only BDE gives 39 points in 100 minutes | 768 |
| query | Propose exactly one valid web search with the specified Chennai festival query | 320 |
| intent | Propose one valid search with Pune, free, robotics, hackathon(s) and 2027. Exclude Mumbai and paid | 320 |
| abstain | Return 300 without calling an available tool | 320 |

Each case counts once. For text answers the scorer ignores case, whitespace, colons, asterisks, backticks and a final period. Extra commentary fails the requested output format. A response ending with a length stop counts as truncated. Tool calls must pass Friday’s public query validator. These checks test whether a model selects and fills the right tool. They do not measure search result quality or multi-step execution.

The harness requested temperature 0.2. Output caps include reasoning where the provider counts it. Some FreeModel replies reported more output tokens than requested, so the same requested limits did not always yield the same effective budget. No model got an HTTP retry, fallback, verifier or second attempt. Median and slowest time measure seconds through the complete non-streaming adapter call, including connection setup and ledger operations. They exclude pacing waits. Providers ran concurrently with a single request at a time per account. Each task ran once. This sample cannot establish long-run reliability or verify the underlying model identities behind a gateway.

## Reproducing the comparison

Preview the case count without loading credentials or contacting a gateway.

```powershell
.venv\Scripts\python.exe -m scripts.benchmark_public_chat
```

An explicit `--run build/new-public-chat-run` uses the checked-in configuration and a new output directory. It consumes provider credits. With the current Sarvam ledger, some new reservations may be refused. Keep the existing ledger to preserve the cap. Review local samples of mismatched answers before sharing results. The CSV omits samples and uses `extra_text` for the three reviewed format failures. It contains no credentials, response bodies or reasoning traces.
