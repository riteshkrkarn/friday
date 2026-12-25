# Chat latency by stage

Open **AI usage → Chat latency** on the dashboard, or read `chat_latency` from `GET /v1/telemetry/ai`. Each row corresponds to one `POST /v1/chat/completions` request. Match `session_id` to the existing provider attempts for model names, retry details and reported usage. A local calculation has a timing row even when it has no provider attempts.

## Reading a measurement

Friday uses a monotonic clock, beginning at the Chat metering middleware and stopping after the final response body, including the last streaming frame. An interrupted response stops when the request exits. The server clock excludes client transport outside that boundary, post-response background work and the final timing write. The benchmark also measures elapsed time around the in-process Chat client. That includes test client overhead and application teardown for the request.

| Field | What it measures |
| --- | --- |
| `preprocessing_ms` | Initial local work until the first measured provider, tool or validation step. This includes request parsing, local routing, history selection and setup. If there are no such steps it covers the request. |
| `provider_ms` | Metered HTTP and SDK attempts through response processing or stream completion. This includes network and service time, SDK overhead and any wait inside an open attempt. It cannot separate network latency from model inference. |
| `tool_ms` | Time executing tools in the worker, including failed executions. A rejected proposal or a cached result that bypasses execution adds no tool call. |
| `validation_ms` | Local meeting-place reconciliation when applicable and final agent response checks. |
| `other_ms` | Remaining time after the first measured stage, including routing between steps, waits between attempts, accounting and output formatting. |
| `total_ms` | Server wall time. The five durations add up to this within rounding. |

The [timer](../../src/friday/core/chat_latency.py) shares one clock across request workers. Concurrent intervals count once, with provider time taking priority over tools, followed by validation. Counts still include all measured invocations. Quota denials before a send add no provider time. Provider reports without a measured request are excluded. HTTP status and the interrupted flag describe response transport. They do not grade the answer.

Timings follow local AI usage settings. The [monitor](../../src/friday/telemetry/ai_usage.py) stores numeric timings, counts, transport flags, timestamps and generated run IDs for seven days. It returns the latest 20, clears them through the existing telemetry reset and excludes them from MetricAI export. No prompts, tool arguments or answer text are stored in the timing rows.

## Per-request timings

Open **AI usage** and read **Duration** for each provider attempt. Friday measures the full request locally. Additional lines appear when the provider returns phase timings. A reported zero is shown as zero. Missing phases stay absent, including for failed requests and older records.

In `GET /v1/telemetry/ai`, join each `calls[]` entry to its Chat row by `session_id`. The optional `timing` object holds these fields in milliseconds.

| Field | Source |
| --- | --- |
| `request_ms` | Friday's monotonic clock from entry into the admitted HTTP or SDK operation through processing the response, interruption or stream termination. This excludes quota admission and final accounting. |
| `queue_ms` | Provider-reported time waiting in its queue. |
| `prompt_ms` | Provider-reported time processing the input. |
| `generation_ms` | Provider-reported time generating the output. |
| `provider_total_ms` | Total as reported by the provider. Queue time may be separate. |

The existing `latency_ms` covers the wider attempt lifecycle in whole milliseconds. `first_token_latency_ms` is available for observed streaming output. A streamed Chat reply can use a non-streaming upstream request. Reported phases are already inside the observed request and must not be added to it. Subtracting provider time from a request does not isolate network time. SDK overhead, buffering and waits inside an open attempt can also contribute.

Friday reads numeric `queue_time`, `prompt_time`, `completion_time` and `total_time` from compatible `usage` or `x_groq.usage` payloads in [seconds](https://console.groq.com/docs/responses-api#detailed-usage-metrics). It converts [Ollama durations](https://docs.ollama.com/api/chat) from nanoseconds. Later stream snapshots update only the fields they supply. The new fields stay local and expire with the attempt after seven days.

The release runner saves Chat rows in `timings[]` and the long-chat benchmark saves its row in `latency`. Each includes an `attempts` list grouped by Chat request before the temporary profile is removed. The report omits session IDs, prompts, responses and headers. See the [single-request verification](request-latency.md).

## Measurements

The [six samples](chat-latency.csv) include the recorded Groq travel reply and a local calculator request in both JSON and streaming Chat, followed by one live JSON request per provider. The offline travel test substituted the recorded response at the engine boundary. It used no provider and ran both local checks. The calculator required one tool call and no model. The first offline request includes cold initialization. Differences between these individual samples cannot establish typical latency or a streaming advantage.

| Run | Preprocessing | Provider | Tools | Validation | Other | Server total | Chat client |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Offline travel · JSON | 395.909 | 0 | 0 | 0.697 | 3.287 | 399.893 | 410.39 |
| Offline calculator · JSON | 13.836 | 0 | 0.326 | 0.035 | 2.989 | 17.186 | 28.97 |
| Offline travel · streaming | 20.108 | 0 | 0 | 0.293 | 1.530 | 21.931 | 35.90 |
| Offline calculator · streaming | 12.960 | 0 | 0.427 | 0.030 | 2.903 | 16.319 | 27.43 |
| NIM · JSON | 277.921 | 3,558.463 | 0 | 0.582 | 24.939 | 3,861.904 | 3,869.49 |
| Groq · JSON | 130.519 | 776.916 | 0 | 0.778 | 15.508 | 923.721 | 929.17 |

All times are milliseconds. The first five columns sum to the server total within 0.001 ms on every row. The two live provider calls accounted for 92.14% of server time on NIM and 84.11% on Groq. The two validation checks together took less than 1 ms on each. These new observations cannot assign a cause to earlier live latency changes.

### Live quality and quota

Each provider received the [same station follow-up](../../tests/release/history_cases.py) in a fresh temporary profile on December 24, 2026 UTC. The question followed 50 prior messages. Both prompts contained 34 messages including all four required pieces of evidence. Each used temperature zero, a 512-token output ceiling and personal memory disabled. No tool was needed for this question. Both returned HTTP 200 with no retry, fallback or rate limit.

| Provider and model | Input tokens | Output tokens | Total tokens | Quality |
| --- | ---: | ---: | ---: | ---: |
| NIM · Nemotron 3.5 Super VL 120B | 2,422 | 133 | 2,555 | 4/4 |
| Groq · GPT-OSS 120B | 2,063 | 179 | 2,242 | 4/4 |

The provider usage reports total 4,797 tokens. Both final answers placed the meeting under the blue clock at 08:20, identified Tom as the ticket holder and excluded the earlier time and unrelated Sunday plan. Each provider reported the same input token count as the [previous station comparison](indirect-corrections.md). The timing data stays outside the prompt.

Before the live runs, the isolated backend snapshot passed 255 offline tests, including the 70-case Chat suite in both modes. The three AI usage dashboard tests and the TypeScript build check passed.

## Reproduction

Run `python -m pytest -q tests/telemetry/test_chat_latency.py tests/telemetry/test_ai_metering.py tests/engine/test_quotas.py tests/release/test_history_cases.py tests/agents/test_history_selection.py tests/agents/test_phase4_history_lookup.py tests/agents/test_native_openhands.py tests/server/test_phase10_context.py tests/agents/test_tool_selection.py tests/release/test_gate.py` and run `npm test -- src/components/Dashboard/AIUsage.test.tsx` in `frontend`. The latency tests exercise the station replay, local tool, mocked fallback, interruptions, nested and concurrent work, privacy, opt-out, persistence and reset. Live runs use the [long-chat benchmark](../../tests/release/long_chat.py) with `--case station`. The [benchmark instructions](long-chat.md) cover the opt-in and one-request cap. Use a fresh output file per run.
