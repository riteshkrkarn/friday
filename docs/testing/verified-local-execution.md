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
