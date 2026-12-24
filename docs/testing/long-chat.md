# Selective history in long chats

The [follow-up with interleaved topics](history-switches.md) tests corrections, pronouns and topic resets. The [indirect correction comparison](indirect-corrections.md) covers the missed change of meeting place.

## Scope

For focused questions in long conversations, Friday [selects complete exchanges](../../src/friday/agents/history_selection.py) locally. It keeps the first exchange, the last two, the working objective, recognized constraints and corrections, matches in both speakers’ text and the exchanges next to those matches. The current request stays intact. History stays in its original role and order.

Selection requires the built-in history reader, at least eight ordinary user and assistant pairs and at least 1,024 characters saved after adding the lookup instructions. The reader is available when the conversation plus the request exceeds 6,000 characters or a previous answer exceeds 512 characters. Prior tool calls, attachments, detected topic resets, ambiguous actions, broad comparisons, summaries and questions without a distinctive match keep the existing context handling.

Policy and local routing can inspect the original conversation. A reduced view is read-only. Its system instructions identify omitted message ranges by their original numbers. The model can search the history or request an excerpt during that run. A lookup may need another model turn. The selector uses word overlap and rules, so it can miss an implicit reference or a paraphrase.

## Method

The [benchmark](../../tests/release/long_chat.py) ran against the Friday sources at `7ce6e764` and the implementation in this commit. Both used the same synthetic conversation with 22 earlier exchanges. The first request sets the format and original venue. An assistant answer supplies the access phrase. A later correction replaces Maple Hall with Cedar Annex. The final exchange supplies the time.

The grader checks the corrected venue without the old venue, the earlier phrase, the recent time and the entire one-line response in the requested order. It ignores case and spacing around the separators. The reference answer is `Cedar Annex | mint compass | 14:35`.

Elapsed time runs from local Chat submission through the complete response. Each measurement uses a fresh temporary profile with personal memory, capture and model planning disabled. The [per-run measurements](long-chat.csv) separate input estimates from raw provider usage. Empty fields indicate unavailable or inapplicable data.

## Offline checks

All 192 targeted tests passed, including the 70-case offline release suite in both Chat modes. Tests cover alternative topics, access to omitted messages, cleanup between requests, write rejection and fallbacks for ambiguous requests.

| Chat mode | Messages sent to mock | Estimated input | Local elapsed time | Required evidence |
| --- | ---: | ---: | ---: | ---: |
| JSON | 46 → 22 | 3,367 → 2,235 | 176.69 → 79.16 ms | 4/4 → 4/4 |
| Streaming | 46 → 22 | 3,367 → 2,235 | 186.84 → 46.69 ms | 4/4 → 4/4 |

The input estimate includes the tool schemas. Both modes kept the exact text, roles and order of the four messages and the current question. Offline replies are scripted, so only prompt retention and transport behavior are meaningful here. No outbound requests were made. Local timings include startup effects inside Chat.

## Live comparison

Each provider received one JSON Chat request per version with temperature zero and a 512-token output ceiling. The network guard permits one outbound request per run. The benchmark reads usage directly from the HTTP response, including reasoning within completion tokens.

| Provider and model | Input tokens | Output tokens | Total tokens | Total saved | Chat latency | Quality checks |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| NIM · Nemotron 3.5 Super VL 120B | 2,985 → 2,125 | 146 → 146 | 3,131 → 2,271 | 27.47% | 3,201.56 → 3,309.07 ms | 4/4 → 4/4 |
| Groq · GPT-OSS 120B | 2,605 → 1,788 | 164 → 213 | 2,769 → 2,001 | 27.74% | 987.59 → 880.13 ms | 4/4 → 4/4 |

The four requests on December 24, 2026 all returned HTTP 200 with normal completion. No retries, rate limits or follow-up calls occurred. Each provider received 46 messages before selection and 22 afterward. Both answered with the corrected venue, earlier access phrase and recent time in the requested format.

Combined input fell from 5,590 to 3,913 tokens (30.00%). Groq used 49 more completion tokens, leaving a net saving of 1,628 total tokens across the two answers (5,900 → 4,272, down 27.59%). NIM took 107.51 ms longer and Groq took 107.46 ms less. Each comparison covers one prompt per provider. The results support a token saving on this task. Typical latency and quality across different conversations remain unmeasured.

## Reproduction

Run these offline checks from the repository root.

```sh
python -m pytest -q tests/agents/test_history_selection.py tests/agents/test_phase4_history_lookup.py tests/agents/test_native_openhands.py tests/server/test_phase10_context.py tests/agents/test_tool_selection.py tests/release/test_gate.py
python -m tests.release.long_chat --provider offline --output offline.json
python -m tests.release.long_chat --provider offline --stream --output offline-stream.json
```

For a live check, set `FRIDAY_RUN_CLOUD_TESTS=1` and the matching `NIM_API_KEY` or `GROQ_API_KEY`, then choose `--provider nim` or `--provider groq`. Each run requires a new output filename. To reproduce the baseline, keep this benchmark and its release runner and place the archived `src` directory from `7ce6e764` first on the Python import path.
