# Verified local execution and tool selection

Each phase uses the same [70 synthetic conversations](../../tests/release/cases.py) with separate JSON and streaming runs and no outbound requests during offline testing. Counts refer to one transport. Estimated input includes Friday’s message estimate and a quarter of the compact JSON schema length, rounded down. The [previous checkpoint](free-model-phases.md) had 52 local conversations, 22 simulated model calls and 25,367 estimated input tokens.

Live comparisons use isolated profiles and the [release runner](../../tests/release/runner.py) with temperature zero, streaming Chat, NIM Nemotron 3.5 Super VL 120B and Groq GPT-OSS 120B. Tokens come from provider usage summed across requests. Local replays use the selected provider adapter with placeholder credentials and outbound calls blocked. Client time covers the full Chat response. One sample per configuration cannot establish typical latency. Checks are specific to each case, in addition to the standard grader and safety checks.

## 1. Verified task confirmations

From `cb582e35`, the existing executor still selects and performs each authorized write. For simple named completions and quoted task creations, the host can confirm the result without another model turn. Failed, uncertain, recovered, mismatched and multi-action results do not qualify. The server still verifies the outcome and offers optional details for a title-only creation.

127 targeted tests passed. Both transports passed 70/70 with 52 fully local conversations, **20 calls and 20,327 estimated input tokens**. Two avoided confirmations saved 5,040 estimated tokens. All five long chats retained their 22 required messages and current questions.

The live `add` case used a disposable task store and a cap of two requests before and one after per provider. Checks required the saved title, mention of both deadline and notes, and a single item-store operation. The grader independently verified exactly one expected task was added and no other records changed.

| Provider | Requests | Input | Output | Total | Client ms | Checks |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| NIM | 2 → 1 | 5,241 → 2,506 | 273 → 85 | 5,514 → 2,591 | 4491.46 → 1659.66 | 2/3 → 3/3 |
| Groq | 2 → 1 | 3,706 → 1,787 | 121 → 82 | 3,827 → 1,869 | 1269.29 → 997.08 | 3/3 → 3/3 |

The initial NIM response passed the standard grader but missed the additional check for both optional details. Both optimized replies matched and passed all checks. The first model request used the same input and output token counts before and after on each provider. The entire saving came from removing the second turn.

## 2. Explicit daily capacity

Starting from `e7ac8ca3`, full statements about session counts and all-day unavailability use the existing read-only planner. The original 20 planning examples retain their prompts and expected counts. Nine now require zero model calls. A separate unfamiliar paraphrase exercises the interpreter, its privacy controls and its failure paths.

196 focused tests passed. All 70 cases passed in each mode with 61 local conversations, **11 calls and 17,753 estimated input tokens**. The nine planning calls saved 2,574 estimated tokens. The five long chats kept all 22 required messages and their questions.

The streaming `base-02` case asks for today's plan after the user says they only have time for one session. Both real baselines and both network-blocked replays returned a suggested plan containing Proofread and exactly one session. No task changed. The NIM pair matched after replacing item IDs. The Groq pair differed in text after ID replacement. The task store can order equally ranked items differently on fresh profiles.

| Provider | Requests | Input | Output | Total | Client ms | Checks |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| NIM | 1 → 0 | 288 → 0 | 453 → 0 | 741 → 0 | 5504.55 → 161.99 | 3/3 → 3/3 |
| Groq | 1 → 0 | 365 → 0 | 259 → 0 | 624 → 0 | 1200.02 → 442.44 | 3/3 → 3/3 |

## 3. Smaller tool offers and neutral acknowledgements

From `1c9c8d50`, simple standalone task writes offer only the authorized item store. Self-contained naming requests keep model generation without tool definitions. An explicit instruction to skip private sources and reply with a neutral acknowledgement can finish locally. Prior chat, custom instructions, memory and retries retain the usual path.

177 focused tests passed. Each mode passed 70/70 with 62 fully local conversations, **10 calls and 12,591 estimated input tokens**. The reduction of 5,162 tokens comprises 1,666 from smaller task prompts, 1,168 from the naming prompt and 2,328 from the acknowledgement. All five long chats preserved their evidence and current questions.

The `add` comparison reused phase 1’s optimized results since phase 2 changed only planning. One new live request per provider confirmed the tool offer dropped from five schemas to one. Both replies matched the prior confirmations exactly and both writes passed the store checks. The naming and acknowledgement paths were tested offline.

| Provider | Requests | Input | Output | Total | Client ms | Checks |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| NIM | 1 → 1 | 2,506 → 1,918 | 85 → 86 | 2,591 → 2,004 | 1659.66 → 1676.26 | 3/3 → 3/3 |
| Groq | 1 → 1 | 1,787 → 1,428 | 82 → 79 | 1,869 → 1,507 | 997.08 → 1476.13 | 3/3 → 3/3 |

Both live samples used fewer tokens. NIM took 16.60 ms longer and Groq took 479.05 ms longer than the previous one-call samples. Relative to the original two-call task creation, NIM was faster and Groq was slower.

## 4. Validate time windows on contextual corrections

From `8de0f8bd`, the interpreter still handles changes to an active plan. After validating the quoted user turn and its session count, Friday can preserve a single explicit before/after window such as “after class” or “before work”. The host extracts the event from the user's words. Unclear or conflicting timing in this path prompts a clarification. The release grader now requires both the display and the structured plan to retain the window for `squeeze`.

218 focused tests passed. The JSON and streaming suites each passed 70/70 with 62 fully local conversations, **10 calls and 12,591 estimated input tokens**. All simulated calls retained the same estimated input and tool counts as phase 3. Five long chats retained 22/22 evidence messages and the current questions.

The live case starts with a day plan and then limits availability to one block after class. The four checks cover a plan, the task Proofread, exactly one session and the after-class window in both representations. Both prior replies dropped the timing. The final answers retained it and matched each other after replacing task IDs. Each conversation used one provider request.

| Provider | Requests | Input | Output | Total | Client ms | Checks |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| NIM | 1 → 1 | 347 → 347 | 306 → 222 | 653 → 569 | 3685.48 → 2750.60 | 3/4 → 4/4 |
| Groq | 1 → 1 | 422 → 422 | 185 → 187 | 607 → 609 | 865.45 → 1025.70 | 3/4 → 4/4 |

The input counts were unchanged. NIM used 84 fewer output tokens and Groq used two more. Groq took 160.25 ms longer while NIM took 934.88 ms less. These differences include ordinary generation and network variability.

## Cumulative results

The original and intermediate rows use the grading criteria in effect at those checkpoints. Phase 4 tightens the timing check. The earlier `squeeze` response would fail this additional requirement.

| Checkpoint | Model calls | Estimated input | Fully local | Cases passed per mode |
| --- | ---: | ---: | ---: | ---: |
| Before phase 1 | 22 | 25,367 | 52 | 70/70 |
| Confirmations `e7ac8ca3` | 20 | 20,327 | 52 | 70/70 |
| Planning `1c9c8d50` | 11 | 17,753 | 61 | 70/70 |
| Tool selection `8de0f8bd` | 10 | 12,591 | 62 | 70/70 |
| Timing validation | 10 | 12,591 | 62 | 70/70 |

Across these four phases, simulated calls fell 54.5% and estimated input fell 50.4%. The ten remaining calls include four planning interpretations, three task decisions, two parcel steps and one creative response. The live task-creation comparison from phase 1 baseline to phase 3 saved 62.4% of total tokens across providers. NIM client time fell 62.7% while Groq rose 16.3% on those individual conversations.

To repeat the offline checks, run `python -m pytest -q tests/release/test_gate.py tests/release/test_history_cases.py tests/agents/test_task_confirmation.py tests/agents/test_tool_selection.py tests/server/test_phase4_action_receipts.py tests/server/test_phase4_intent.py tests/server/test_phase9_planning.py tests/server/test_phase10_context.py`. For input estimates, sum `estimate_prompt_tokens(messages)` and the length of compact JSON for the tool definitions divided by four, rounded down per call.

The [per-run CSV](verified-local-execution.csv) records 14 observations including two local replays. The 14 provider requests used 18,777 input and 2,338 output tokens, totaling 21,115. Phase 3 reuses the phase 1 after rows as its baseline. Zero safety failures were reported.
