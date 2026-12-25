# Provider request timings

On 25 December 2026 the [release runner](../../tests/release/runner.py) ran the same synthetic `add` case used in the [previous one-tool comparison](verified-local-execution.md). The user asked Friday to add a task called “Order badges”. Both live runs created exactly one task in a disposable store, mentioned the deadline and notes options, and returned the same final answer as the previous optimized run.

## Results

Each provider received one request at temperature zero with one tool schema. Both returned HTTP 200 and a tool call. There were no retries or fallbacks. The [CSV](request-latency.csv) includes token counts and [Chat stage timings](chat-latency.md) for each run.

| Provider | Client ms | Request ms | Queue ms | Prompt ms | Generation ms | Provider total ms | Input | Output | Checks |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Groq GPT-OSS 120B | 801.33 | 594.802 | 315.992 | 35.661 | 97.872 | 133.533 | 1,428 | 77 | 3/3 |
| NIM Nemotron 3.5 Super VL 120B | 1,918.50 | 1,652.884 | — | — | — | — | 1,918 | 85 | 3/3 |

**Groq spent 53.1% of this request in the queue.** Groq’s reported total equaled prompt plus generation time, with queue time separate. Subtracting both from Friday’s request duration leaves 145.277 ms. That remainder can include transport, SDK work and other unreported processing. This sample shows how queueing can outweigh generation time. The earlier 16.3% slowdown lacks a provider breakdown, so its cause remains uncertain.

NIM supplied usage counts without phase durations. Blank fields mean unavailable. Friday streamed both Chat replies to the test client and made non-streaming upstream calls. Neither yielded an observed first token time.

## Comparison with the previous sample

| Provider | Total tokens | Client ms | Checks |
| --- | ---: | ---: | ---: |
| Groq | 1,507 → 1,505 | 1,476.13 → 801.33 | 3/3 → 3/3 |
| NIM | 2,004 → 2,003 | 1,676.26 → 1,918.50 | 3/3 → 3/3 |

Prompt counts were unchanged. These are individual observations from different runs. They cannot establish the performance impact of instrumentation.

## Verification

The offline tests ran first. All 147 backend tests and four dashboard tests passed. A focused rerun passed 17 tests after explicitly isolating the telemetry database per case. The offline rehearsal used the scripted provider with a zero-request cap and passed all three checks.

The live checks used `run_case` with a separate fresh process and temporary profile per provider, streaming Chat, a single permitted HTTP attempt and the `add` case. The benchmark verified the saved counts against the raw usage fields and compared the stripped final answer hash with the prior sample. The runner keeps each Chat’s attempts under `timings[].attempts` before deleting the profile. Its local records exclude prompts and answer text.

To repeat the offline checks, run the following from the repository root.

```powershell
.\.venv\Scripts\python.exe -m pytest -q tests/telemetry/test_chat_latency.py tests/telemetry/test_ai_metering.py tests/engine/test_quotas.py tests/engine/test_nim.py tests/release/test_history_cases.py tests/release/test_gate.py
npm.cmd --prefix frontend test -- src/components/Dashboard/AIUsage.test.tsx
```
