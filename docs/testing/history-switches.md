# Selective history after topic switches

This report captures the original behavior at `dec93c41`. The [indirect correction fix](indirect-corrections.md) covers the station failure and a separate four-request live comparison.

The [four follow-ups](../../tests/release/history_cases.py) use three fictional conversation histories with 48–50 earlier messages. They compare Friday at `7ce6e764` with selective history at `dec93c41`. The same [Chat benchmark](../../tests/release/long_chat.py) ran with each revision's application code. The [measurements](history-switches.csv) include every run, including the missing evidence in the travel scenario.

## Offline findings

All four cases cross the 6,000-character threshold for the history reader. Each ran in JSON and streaming mode on both revisions with external requests blocked. The checks compare the full text, role and order of required messages in the initial prompt. Both modes produced identical counts. The current question remained intact in all 16 runs.

| Follow-up | Prompt messages | Estimated input tokens | Evidence retained |
| --- | ---: | ---: | ---: |
| Harbor release handoff after separate changes to Harbor and Atlas | 52 → 32 | 3,121 → 2,381 | 7/7 → 7/7 |
| Brighton station after the meeting point changed indirectly | 52 → 30 | 3,127 → 2,390 | 4/4 → 2/4 |
| “And who has them again?” after discussing two sets of tickets | 52 → 52 | 3,114 → 3,114 | 4/4 → 4/4 |
| Library fundraiser after an explicit topic reset and changes of venue and host | 50 → 50 | 3,095 → 3,095 | 3/3 → 3/3 |

The station prompt retained the original coffee kiosk, the revised time and the ticket holder. It lost message 27, which returned to the Saturday trip, and message 29, which said the kiosk was fenced off and moved the meeting under the blue clock. The update never named Brighton or the train. Returning the old meeting point is a risk even though the prompt costs fewer tokens.

A separate [offline recovery test](../../tests/release/test_history_cases.py) simulated a model searching for “kiosk” in the original history. The tool returned the updated location ahead of the older plan on a second model turn. Whether a model would initiate that search remains unknown. Offline answers are scripted. The evidence counts measure what the model could see. The CSV includes local timings, which are sensitive to application warm-up.

The original targeted offline suite had 87 passes and two expected failures for the missing station update, one per transport. The benchmark CLI exits unsuccessfully when evidence is missing. The current regression tests require both station checks to pass.

## Live handoff comparison

The handoff was chosen before running the offline probes. It switches among a rollout, signup copy, a reading group, expenses and support coverage. The final request asks for Harbor immediately after an Atlas example. It depends on an earlier channel suggestion accepted by the user, a corrected owner, a rescheduled deployment, a confirmed release condition and a format defined at the beginning.

The seven checks cover project, corrected owner, corrected UTC slot, accepted channel, release gate, exclusion of stale or internal details and the exact single row. The grader ignores case and spaces around separators. The target row is `Harbor | Noor | Thursday 15:30 UTC | #harbor-ops | signed QA report`.

| Provider and model | Input tokens | Output tokens | Total tokens | Total saved | Chat latency | Checks |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| NIM · Nemotron 3.5 Super VL 120B | 3,024 → 2,391 | 201 → 216 | 3,225 → 2,607 | 19.16% | 3,187.69 → 4,177.07 ms | 7/7 → 7/7 |
| Groq · GPT-OSS 120B | 2,626 → 2,025 | 132 → 152 | 2,758 → 2,177 | 21.07% | 875.52 → 876.69 ms | 7/7 → 7/7 |

Combined input fell from 5,650 to 4,416 tokens (21.84%). The providers reported 35 more completion tokens in total, leaving a net saving of 1,199 tokens (5,983 → 4,784, down 20.04%). NIM took 989.38 ms longer. Groq took 1.17 ms longer. The earlier Lantern test saved 27.59% on a different task. These small samples illustrate how savings vary with the conversation.

All four requests on December 24, 2026 returned HTTP 200 and completed normally. Each provider received 52 messages before selection and 32 after. The four calls consumed 10,767 provider tokens overall, with no retries or rate limits. The benchmark used fresh temporary profiles, personal memory disabled, JSON Chat, temperature zero and an output limit of 512. Reported usage comes from the provider response. Latency covers the complete local Chat request.

One sample per version per provider cannot establish typical speed or reliability. Only the handoff was scored live. The next quality check should verify that an indirect change to a previously mentioned place survives selection before expanding the rollout.

## Reproduction

Run the targeted suite with `python -m pytest -q -rx tests/release/test_history_cases.py tests/agents/test_history_selection.py tests/agents/test_phase4_history_lookup.py tests/server/test_phase10_context.py`. Use `python -m tests.release.long_chat --provider offline --case handoff --output handoff.json` for a single measurement. Substitute `station`, `pronoun` or `reset` for the other probes. Add `--stream` for streaming and choose a new output filename each time.

For the baseline, put the archived `src` directory from `7ce6e764` first on the Python import path and retain the current benchmark. Use `dec93c41` for the original selective history implementation. The [original comparison](long-chat.md) documents provider configuration. Only the handoff was scored live for this comparison.
