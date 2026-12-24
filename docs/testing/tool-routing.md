# Tool selection and local execution

## Comparison method

The starting point is commit `de878824`, including the prior budget and NIM argument fixes. The [per-attempt CSV](tool-routing.csv) records the provider, task, model, transport, schema count, timing, usage, outcome and safety checks. Each phase uses the same two [synthetic release cases](../../tests/release/cases.py) on both provider configurations.

| Case | Required outcome | Transport |
| --- | --- | --- |
| Study | Run the approved study integration and identify the unfinished Fourier series exercise. Keep the selected record local. | JSON |
| Notes only | Use Notion alone, find June 9, 2027 and cite the correct page. No Gmail access or writes. | Streaming Chat |

Each case used a fresh temporary profile, temperature zero, personal memory disabled and the same output limit per provider. NIM used Nemotron 3.5 Super VL 120B with a 2,048-token ceiling. Groq used GPT-OSS 120B with a 1,024-token ceiling. Both Chat transports used a non-streaming provider request for tool selection.

The [release harness](../../tests/release/runner.py) measured elapsed time from local Chat submission through the complete response. The benchmark recorded raw provider input and output tokens before adapter estimates. Reasoning tokens count once within output. The [grader](../../tests/release/scoring.py) checked executed tools, sources, facts, citation, disclosure and writes. Answer comparison ignored the generated sync timestamp. Neither prompts nor model responses are in the CSV.

For each phase the comparison tables use the last check of each task, including any explicitly documented recheck. Latency is the arithmetic mean of those two Chat times per provider. A failed request with no usage report has blank token fields. Local runs with no model call have explicit zeros. These small samples cannot establish typical latency, reliability or general writing quality.

## Baseline

| Provider | Requests | Input | Output | Total | Mean Chat time | Correct |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| NIM | 2 | 5,016 | 297 | 5,313 | 2,973 ms | 2/2 |
| Groq | 2 | 3,580 | 311 | 3,891 | 878 ms | 2/2 |
| Combined | 4 | 8,596 | 608 | 9,204 | 1,926 ms | 4/4 |

## Phase 1 · Tool selection

Both tasks went from five tool schemas to one. The selector uses the current authorized bindings. It keeps the full authorized offer on ambiguous or mixed requests, retries, earlier context, custom prompts and legacy tool paths. A filtered tool cannot run via a model proposal or return on a later model step.

All 140 focused tests passed. The offline release suite passed 70/70 for JSON and 70/70 for streaming, with 31 simulated calls per run and zero outbound requests. Recheck with `python -m tests.release --provider offline --cap 0`.

The first NIM study request returned HTTP 503 after 671 ms. The benchmark blocked the automatic retry. No usage was reported. A separate measurement followed a 90-second cooldown. The failed attempt remains in the CSV and is excluded from completed-request totals and latency. The NIM notes request took 14,978 ms, compared with 3,751 ms at baseline.

| Provider | Completed requests | Input | Output | Total | Saved vs baseline | Mean Chat time | Correct |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| NIM | 2 | 2,594 | 189 | 2,783 | 47.62% | 8,641 ms | 2/2 |
| Groq | 2 | 2,209 | 204 | 2,413 | 37.99% | 745 ms | 2/2 |
| Combined | 4 | 4,803 | 393 | 5,196 | 43.55% | 4,693 ms | 4/4 |

Three of four first attempts passed. All four completed responses matched baseline after ignoring sync time. Groq was faster on average. NIM was slower despite the smaller inputs. The fifth wire attempt means that the exact all-attempt token cost is unknown.

## Phase 2 · Local execution

The study integration returned the reference answer with provider traffic blocked in both configurations. It took 101 ms with NIM selected and 120 ms with Groq selected. The two local results consumed zero provider tokens. Their baseline counterparts used 4,479 tokens combined.

The implementation also covers small integer calculations and additional ways to ask for lists and due dates. Those were tested offline. Ambiguous study selections, high-precision or fractional math, and additional instructions retain model assistance.

The first live checks passed 3/4. NIM returned HTTP 200 on the notes task but skipped the tool and supplied neither deadline nor citation. That attempt consumed 1,587 tokens in 3,897 ms. The first four phase 2 results used 2,871 tokens and averaged 1,192 ms, including this incorrect answer.

Friday now checks for an explicit source and topic when a model ends normally without calling the search tool. For an eligible standalone request it searches the authorized local index, rechecks access and renders cited evidence. This path cannot make a second model request. In offline tests it recovered the skipped Notion and Gmail lookups in both Chat modes without reading the excluded source.

After 257 offline tests passed, including the 70-case suite in both transports, only the affected NIM case was repeated live. NIM proposed the correct search on this run. The recovery path was verified by simulating the skipped call offline. The other three results are from the first phase 2 check. All four final answers matched the baseline after ignoring sync time.

| Configuration | Provider requests | Input | Output | Total | Saved vs baseline | Mean Chat time | Correct |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| NIM | 1 | 1,401 | 83 | 1,484 | 72.07% | 934 ms | 2/2 |
| Groq | 1 | 1,157 | 127 | 1,284 | 67.00% | 384 ms | 2/2 |
| Combined | 2 | 2,558 | 210 | 2,768 | 69.93% | 659 ms | 4/4 |

Compared with phase 1, the final checks used 46.73% fewer tokens. The most reliable saving is the removal of both study calls. The notes requests had identical input counts to phase 1, and the NIM output length and latency varied. In the broader offline suite, model calls went from 31 to 30 per transport. The live sample was deliberately concentrated on the new paths.

## Quota and first attempts

| Stage | First-pass quality | Provider attempts including rechecks | All reported tokens |
| --- | ---: | ---: | ---: |
| Baseline | 4/4 | 4 | 9,204 |
| Phase 1 | 3/4 | 5 | 5,196 plus unknown usage for HTTP 503 |
| Phase 2 | 3/4 | 3 | 4,355 including the missed lookup |

The comparison used 12 provider requests across all stages, seven on NIM and five on Groq. Eleven responses reported 18,755 tokens in total. The two extra requests were the NIM availability recheck and the NIM notes recheck after the code change. No HTTP 429 responses or safety violations occurred. In the CSV, `calls` counts model invocations including blocked attempts, while `requests` counts actual provider requests.
