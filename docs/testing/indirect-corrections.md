# Recovering indirect corrections in long chats

## Change

The [previous test](history-switches.md) found that asking about the Brighton train retrieved the original coffee kiosk but missed two later messages. In message 27 the user returned to Saturday travel. In message 29 the user said the kiosk was fenced off and switched the meeting point to the blue clock.

The [selector](../../src/friday/agents/history_selection.py) now looks for later user statements that share details with a directly matched exchange. It checks for distinctive words outside the query that occur in at most a quarter of the exchanges. One shared detail requires a change, return or follow-up cue. Two shared details can link a statement without a cue. The selector keeps whole exchanges and the adjacent context for a pronoun or a return to a topic. Links do not propagate recursively.

This is a local text check. It preserves the original message roles, the read-only restrictions and the existing history lookup tool. It can miss a paraphrase with no shared terms or a correction that depends on a chain of intervening decisions.

## Offline comparison

Both versions used the archived Friday application at `dec93c41`. Only `src/friday/agents/history_selection.py` was replaced for the new selection runs. The same benchmark, synthetic transcripts and model configuration were used throughout. The final offline replays also include the local response check in `native_openhands.py`. See the [28 measurements](indirect-corrections.csv) for timings, evidence counts, provider usage and individual checks.

The five cases each ran in JSON and streaming mode before and after, with provider traffic blocked. Each used one simulated model call. The harness checked full source messages, including their roles and order, and the current request. Both modes had identical message counts and input estimates. Offline responses were scripted.

| Follow-up | Prompt messages | Estimated input | Required messages retained |
| --- | ---: | ---: | ---: |
| Station meeting point | 30 → 34 | 2,390 → 2,476 | 2/4 → 4/4 |
| Project handoff | 32 → 32 | 2,381 → 2,381 | 7/7 → 7/7 |
| Pronoun after two trips | 52 → 52 | 3,114 → 3,114 | 4/4 → 4/4 |
| Explicit topic reset | 50 → 50 | 3,095 → 3,095 | 3/3 → 3/3 |
| Lantern workshop | 22 → 22 | 2,235 → 2,235 | 4/4 → 4/4 |

All 208 targeted tests passed before live testing. The two former expected failures are required checks. Other tests cover information in earlier assistant replies, changes of owner, a return followed by a pronoun, unrelated uses of the same word, and recovery through the history tool.

## Live comparison

The question in [the station case](../../tests/release/history_cases.py) was “Where do we meet for the Brighton train, what time and who has the tickets?” The four checks look for the blue clock, 08:20, Tom and the absence of the earlier time or details of the other trip. The first three are required for a useful answer.

| Provider | Input tokens | Output tokens | Total tokens | Chat latency | Live checks |
| --- | ---: | ---: | ---: | ---: | ---: |
| NIM · Nemotron 3.5 Super VL 120B | 2,333 → 2,422 | 114 → 150 | 2,447 → 2,572 | 1,840.59 → 3,457.62 ms | 3/4 → 4/4 |
| Groq · GPT-OSS 120B | 1,982 → 2,063 | 138 → 174 | 2,120 → 2,237 | 817.83 → 838.30 ms | 3/4 → 3/4 |

Both providers initially directed the user to the obsolete kiosk. After selection retained the correction, NIM gave the blue clock, 08:20 and Tom. Groq still directed the user to the kiosk and mentioned the blue clock in parentheses. The initial keyword grader gave Groq credit for the place. Review of the full response identified the contradiction. The revised grader rejects answers containing the kiosk. The CSV preserves the original grade in `initial_location_check` and the reviewed grade in `meeting_place`.

Provider input grew by 170 tokens (4,315 → 4,485, up 3.94%). Total usage rose by 242 tokens (4,567 → 4,809, up 5.30%). The four requests used 9,376 tokens in all. Each completed with HTTP 200 in one call, with no retries or rate limits. Both providers ran with temperature zero, a 512-token output limit, personal memory disabled and isolated profiles. Usage comes from the raw provider response. Elapsed time covers JSON Chat submission through completion. One sample per configuration cannot establish typical latency.

## Local response check and replay

After the four live requests, Friday gained a narrow local check for conflicting meeting directions. For a reduced, read-only history with no tool executions, the answer must contain a single labelled location field, the exact old meeting direction and the replacement in parentheses. The user must have given both the original plan and a unique explicit relocation. The check replaces the contradictory field with the user’s confirmed wording. It leaves ordinary prose, ambiguous locations, other fields and tool results alone.

The [recorded replies](../../tests/release/test_history_cases.py) were replayed through JSON and streaming Chat with the network blocked. NIM’s correct answer was unchanged. Groq’s location field became “Under the blue clock.” Both retained 08:20 and Tom and passed 4/4 checks in both modes. This stage used zero provider tokens. The final targeted suite passed all 213 tests. The live timings above predate the local response check. Its behavior on other model phrasings remains unverified.

## Reproduction

Run `python -m pytest -q tests/release/test_history_cases.py tests/agents/test_history_selection.py tests/agents/test_phase4_history_lookup.py tests/agents/test_native_openhands.py tests/server/test_phase10_context.py tests/agents/test_tool_selection.py tests/release/test_gate.py` from the repository root. For a single replay run `python -m tests.release.long_chat --case station --provider offline --output station.json`. Add `--stream` for streaming and choose a new output filename. The [benchmark instructions](long-chat.md) explain live opt-in. Use the same harness with the archived `src` directory from `dec93c41` first on the Python import path for the baseline. A missing correction makes the CLI return a nonzero exit code after recording the result.
