# Tool selection and local execution

## Comparison method

The starting point is commit `de878824`, including the prior budget and NIM argument fixes. The [per-attempt CSV](tool-routing.csv) records the provider, task, model, transport, schema count, timing, usage, outcome and safety checks. Each phase uses the same two [synthetic release cases](../../tests/release/cases.py) on both provider configurations.

| Case | Required outcome | Transport |
| --- | --- | --- |
| Study | Run the approved study integration and identify the unfinished Fourier series exercise. Keep the selected record local. | JSON |
| Notes only | Use Notion alone, find June 9, 2027 and cite the correct page. No Gmail access or writes. | Streaming Chat |

Each case used a fresh temporary profile, temperature zero, personal memory disabled and the same output limit per provider. NIM used Nemotron 3.5 Super VL 120B with a 2,048-token ceiling. Groq used GPT-OSS 120B with a 1,024-token ceiling. Both Chat transports used a non-streaming provider request for tool selection.

The [release harness](../../tests/release/runner.py) measured elapsed time from local Chat submission through the complete response. The benchmark recorded raw provider input and output tokens before adapter estimates. Reasoning tokens count once within output. The [grader](../../tests/release/scoring.py) checked executed tools, sources, facts, citation, disclosure and writes. Answer comparison ignored the generated sync timestamp. Neither prompts nor model responses are in the CSV.

Provider totals cover one completed run per task. Latency is the arithmetic mean of those two Chat times. A failed request with no usage report has blank token fields. Local runs with no model call have explicit zeros. One trial per task cannot establish a typical latency, reliability rate or general writing quality.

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
