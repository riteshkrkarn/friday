# Local planning interpretation

The [release suite](../../tests/release/cases.py) now handles four more conversations without a model. The [availability parser](../../src/friday/agents/specialists/availability.py) accepts a complete day-off statement or an explicit work limit alongside a day-planning request. An empty calendar alone or a travel day alone is insufficient. These statements can constrain a later plan without initiating one.

The [follow-up handler](../../src/friday/agents/specialists/followups.py) recognizes a single session with one explicit window on an active plan for today. It uses the same [window vocabulary](../../src/friday/agents/specialists/interpretation.py) as the model evidence validator. Repeating a plan keeps the latest window. Ambiguous timing, unsupported dates, multiple windows and extra actions keep their existing routes. The normal workload review and scheduler still select tasks. The four flows are read-only.

## Offline verification

| Per transport | [Before](local-task-creation.md) | After |
| --- | ---: | ---: |
| Correct conversations | 70/70 | 70/70 |
| Fully local conversations | 63 | 67 |
| Scripted model calls | 9 | 5 |
| Estimated input tokens | 10,818 | 9,586 |
| Outbound requests | 0 | 0 |

Both JSON and streaming eliminated four calls (44.4%) and 1,232 estimated input tokens (11.4%). The individual estimates were 293 for `base-18`, 294 for `travel`, 285 for `off` and 360 for `squeeze`. The remaining calls are task completion (two), parcel tracking (two) and creative naming (one). Estimates use `estimate_prompt_tokens(messages)` plus the length of compact JSON for the tool definitions divided by four and rounded down per call. Scripted output sizes do not measure provider usage.

The [additional cases](local-planning-holdout.csv) were selected after the implementation. All 12 new paraphrases passed through Chat in both modes with no model calls. The checks included the correct session count, task selection and literal window when specified, tool use and unchanged storage. Another 24 negative examples exercised the parser and follow-up resolver directly. They checked that questions, unsupported dates, partial evidence, conditions and mixed actions could not force a local decision. They do not measure the quality of a subsequent provider fallback.

Three earlier regression tests exposed the original window reappearing on a repeated plan. They now verify the correction and the repeat. The [planning tests](../../tests/server/test_phase9_planning.py), [context tests](../../tests/server/test_phase10_context.py) and [release gate](../../tests/release/test_gate.py) enforce the local behavior, including zero calls on all four cases.

An early streaming rehearsal of `squeeze` with a scripted provider took 499.10 ms before and 718.34 ms after for the two turns. The revision itself took 126.31 ms and 134.57 ms respectively. Both passed all four checks. This rehearsal included cold local startup and no network wait. It did not demonstrate a local processing speedup.

## Provider comparison

The [measurements](local-planning.csv) cover the streaming `squeeze` conversation at temperature zero. It begins with “Please plan my day.” The user then says “Actually, there's only room for one block after class.” The first turn was already local. The revision measurement isolates the changed turn. Conversation time includes both turns.

Each run used a fresh process, a disposable profile and the same synthetic tasks. The baseline was `16bd00e8`. The optimized runs used the same snapshot with the planning changes applied to isolate concurrent work. Each baseline allowed one request. The optimized runs loaded the corresponding provider adapter with a hard cap of zero sends. Raw usage came from the provider responses. A local result with no requests consumes zero API tokens.

The four checks required an initial and revised plan, the due task Proofread, exactly one session, and “after class” in both the text and structured review. The release grader also checked the date and task identity, tool use, access scope and unchanged records.

| Provider | API calls | Input tokens | Output tokens | Revision ms | Both turns ms | Checks |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| NIM | 1 → 0 | 347 → 0 | 204 → 0 | 8768.28 → 136.03 | 9260.34 → 508.73 | 4/4 → 4/4 |
| Groq | 1 → 0 | 422 → 0 | 187 → 0 | 987.66 → 216.93 | 1597.77 → 818.72 | 4/4 → 4/4 |

NIM saved 551 API tokens. The revision took 98.4% less time and the two-turn conversation took 94.5% less time. Groq saved 609 API tokens. The revision took 78.0% less time and the two-turn conversation took 48.8% less time. After normalizing generated IDs, Groq’s replies matched exactly. The NIM pair differed only in the order of two undated tasks in the workload review. Both plans selected Proofread and preserved the after-class window. The Groq baseline included 306.60 ms of recorded queue time. NIM did not report a separate queue time. Each timing is a single observation. Local load, queueing, generation and network variability can affect these timings.

The NIM model was `nvidia/nemotron-3.5-super-vl-120b-a12b`. The Groq model was `groq/openai/gpt-oss-120b`. [Friday’s NIM adapter](../../src/friday/engine/nim.py) records the higher of the estimate and reported input. On this prompt that was 360, while the provider reported 347. The comparison uses 347. Blank timing fields in the CSV mean that a provider did not report the stage or no request was sent. The CSV’s request and local stage timings refer to the revision only.

## Reproduction

Run `python -m pytest -q tests/server/test_phase8_availability.py tests/server/test_phase8_conversation.py tests/server/test_phase9_planning.py tests/server/test_phase10_context.py tests/server/test_phase13_sources.py tests/server/test_phase16_workflows.py tests/server/test_phase17_privacy.py tests/server/test_quota_status.py tests/agents/test_working_context.py tests/telemetry/test_chat_latency.py tests/release/test_gate.py tests/release/test_history_cases.py` with the repository configuration present and live tests disabled.

The offline suite used `3fe8367f` with the planning changes. Of 381 tests, 375 passed on the first full run. The isolated archive lacked `configs/friday/config.toml`. All six affected tests passed once the file was included. The seven conversations that previously called a model were also checked in both modes on `fccbb152` and `4aa4f244` with the same changes. They produced the same five calls and estimated input totals.

For an opt-in provider comparison, use the [release runner](../../tests/release/runner.py) with only the `squeeze` case, streaming enabled, fresh synthetic profiles, and a one-request cap for each baseline. For the optimized version, set the network cap to zero before running the case with each provider adapter. Inspect the raw response usage via the runner’s network observer. Compare the two Chat POST durations separately and check both the final text and review.
