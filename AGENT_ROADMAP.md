# Friday's agent architecture roadmap

This document covers the first eight prototype phases. [Phases IX–XVII](friday-next.md) cover conversational planning, connected apps and GitHub skills. [JOURNEY.md](JOURNEY.md) records the project's history and [PLAN.md](PLAN.md) describes the original product scope. Checked items cover the tested paths. Live validation is tracked separately.

## 1. Cloud reliability — implemented, live validation pending

- Preserve provider errors so configured fallbacks can respond appropriately, without restarting a partially delivered stream.
- Verify the behavior with mocked-provider tests; still validate actual cloud providers and the packaged desktop application.

## 2. Identity and capability awareness — implemented, live validation pending

- Give the documented native agent Friday's identity, profile and time context.
- Describe the tools and product features available in the running configuration, including reminder and automatic-memory service status.
- Avoid promising tools that are not available. Check actual cloud answers and other startup paths separately.

## 3. Reliable and truthful actions — prototype milestone complete

Friday should distinguish a proposed action, a completed action, and an action whose outcome is unknown. For a multi-step request it should say which parts succeeded and which remain unfinished.

The milestone is complete for the implemented agent-chat and personal-item prototype paths described below. This is a bounded milestone, not a claim that every phrasing, integration or installed desktop build has been verified. Broader intent understanding moves to Phase 4; extending safeguards to other action paths and checking visible progress moves to Phase 6. Installed desktop packaging remains a release-validation task.

- [x] Prevent a failed reported tool call from being presented as successful in agent-backed chat.
- [x] Deduplicate identical item creations within one agent run; provide retry-safe item creation in the item API and Today form when the same idempotency key is reused.
- [x] Ask for an item ID before modifying an item when multiple stored items have the same title.
- [x] Reject an item update or deletion if the request contains exactly one item-shaped ID and the agent selects a different ID.
- [x] Ask for one ID per change when a request contains multiple item-shaped IDs; check quoted saved titles and ask for clarification when multiple saved titles are quoted.
- [x] Block common explicit negations of item creation, update and deletion. These checks are conservative and do not understand every form of negation.
- [x] Warn about uncertain outcomes on interruption, timeout and errors; stop queued tools from starting after cancellation.
- [x] Guard common item-create, update and deletion claims in agent-backed chat when no corresponding successful item-store operation was reported, even if a read-only tool succeeded.
- [x] Check generic responses such as “Done” for recognizable item-write and reminder requests; refuse clear item-write and reminder commands when ordinary chat has no server action tools.
- [x] For recognizable requests to create two to five items of one category, compare completion claims with distinct item IDs actually reported by the store.
- [x] Distinguish an item-store success from an unsupported reminder-scheduling claim in the common save-and-remind case.
- [x] Include validated item IDs for successful item writes when another tool call fails, distinguishing reused saves.
- [x] Support an explicit `request_id` for retrying identical agent-backed chat item-creation calls across requests and server restarts, including intentionally repeated identical items.
- [x] Offer an explicit chat retry after an interrupted or uncertain request, preserving its request ID and original model input for up to 24 hours across browser or desktop restarts when persistent browser storage is available. Clear the local retry record when its conversation is deleted. This does not delete a server-side research checkpoint immediately.
- [x] For item creations tracked with the current request ID format, reject changed details at the same position on retry; preserve compatibility with the earlier retry key for unchanged items.
- [x] Once an item creation has been recorded for a request, prevent a later attempt from introducing additional item creations; report that the new action was not performed.
- [x] On keyed agent-chat retries, block action tools whose prior outcomes cannot be verified; permit selected built-in reads and protected item creation. Report blocked work to the user.
- [x] Allow a replacement attempt to proceed if no action was recorded, while preventing an older attempt from starting an action after ownership changes.
- [x] Prevent a superseded attempt from starting further writes after a retry is registered, including when an earlier action was already recorded. A retry can still reuse a verified prior item save.
- [x] Require a recognized, bounded request for identical item duplicates before accepting the model's duplicate flag; limit it to the requested item category and one identical-item group per request. Other phrasing may require clarification or separate requests.
- [x] Protect recovery of older browser-only items with stable operation keys, and warn when a Today-page change may have completed despite a lost response.
- [x] Support keyed text-capture retries and deduplicate redelivered capture messages when a stable channel, conversation and message ID are available. A repeated message may still receive another confirmation.
- [x] Preserve a successful voice capture when a later notification callback fails.
- [x] Stream request-scoped tool attempts and outcomes during supported agent-backed chat runs; show unfinished attempts as unknown when the stream stops.
- [x] Exercise supported API paths for partial success, interrupted streams, retries and failures with automated tests; run limited synthetic cloud-model scenarios and record user-reported web checks.

Existing safeguards cover specified item and chat paths; an already-running action may still finish after cancellation. Other integrations may have different guarantees.

Tool-less chat's deterministic refusal covers recognizable direct commands only and preserves caller-supplied system prompts and client-supplied tool calls. The item-reference, counted-request and negation checks are intentionally narrow, not general natural-language understanding. Text-capture API callers must provide the same `Idempotency-Key` on retries; capture paths without stable message IDs and voice capture do not yet have equivalent retry identities.

A direct synthetic provider smoke test received HTTP 200 and the expected item-create tool call from Groq `openai/gpt-oss-20b` and NIM `nvidia/nemotron-3-ultra-550b-a55b`, using Friday's item-tool schema. In isolated Friday agent-chat tests, both providers saved one synthetic item and reused it on a retry; the later NIM run also emitted streamed progress. An earlier NIM request returned HTTP 500 and its retry did not save the item; the cause was not established and the failure did not reproduce in the later run. These limited checks do not establish full cloud reliability or verify the packaged desktop application.

After the pre-action retry checkpoint was added, another isolated agent-chat run with each model again saved one synthetic item and reused it on retry. The earlier NIM error remains unexplained.

On 14 December 2026, the user reported successful web-app checks for basic chat, task creation and retrieval, multiple task creation, a negated request, and Today item persistence, filters, status changes, portfolio update and removal. The user did not see tool progress. Phase VI added a persistent summary and automated rendering checks. The model/provider and detailed substeps were not recorded; see [test.md](test.md).

The Phase III regression run passed 124 tests, with three opt-in cloud tests skipped in that run. A separate live run passed all three Groq `openai/gpt-oss-20b` scenarios: a task followed up across turns, clarification for duplicate titles, and a negated update. These use synthetic items and isolated databases. Scripted API tests also cover chat/Today shared storage and retry in streaming and non-streaming modes. The live checks do not establish general model reliability, UI progress visibility or installed desktop behavior.

## 4. Context management and multi-step reasoning — prototype milestone complete

Friday's native agent keeps the original request available during tool use, checks common item changes against the store, and can resume eligible work after an interruption. The [context and memory design](CONTEXT_AND_MEMORY.md) explains how this connects to Phase V. The checks below cover agent-backed chat with the built-in tools. Other agents, caller-supplied tools and installed desktop builds need separate validation.

### Conversation and source selection

- [x] **Keep the objective and constraints.** Reconstruct the active goal, constraints, corrections, candidate IDs and last open question from the supplied turns. Use turn numbers in the system prompt and preserve the original message roles. A new topic resets the working state. [Working context](src/openjarvis/agents/working_context.py)
- [x] **Keep important details under prompt pressure.** Protect the current request. Shorten older tool results and assistant prose first, preserving tool-call IDs, selected item references and closing questions. For informational turns, allow older user messages to shrink while protecting the objective, recent turns and recognizable constraints. Block writes when user history is shortened. The request-scoped history tool can retrieve bounded excerpts of the originals. Oversized prompts may still reach cloud limits. [History tests](tests/agents/test_phase4_history_lookup.py)
- [x] **Ask when the missing detail matters.** Save a clear task title without inventing a deadline and offer optional details after a confirmed save. Ask for missing titles, ambiguous targets or unclear weekday dates. A bare reminder request without a known deadline asks for the task and date and explains the scheduling limit. [Clarification tests](tests/server/test_phase4_clarification.py)
- [x] **Select relevant sources.** Common first-turn lists for tasks, projects, achievements and hackathons and due-today or due-tomorrow lookups use the item tool directly. Respect the request time zone and customized prompts. Skip automatic memory lookup for greetings and simple lists. With memory enabled, rank trusted facts by matching words and recency within a budget. Explicit comparisons can combine up to eight item summaries with available notes, history or a link. [Source tests](tests/server/test_phase4_sources.py)

### Dependent actions and verified results

- [x] **Check prerequisites.** Read explicitly requested pages through the normal tool permissions. For recognized link-dependent actions, require usable results for all requested pages before proceeding. Ask for a smaller batch above four. Stop on failed, empty, uncertain or injection-flagged results and preserve eligible findings. Block changes during recognized source-only requests. [Research and retry tests](tests/server/test_research_checkpoint.py)
- [x] **Verify item changes.** Bind supported commands to IDs, quoted or unquoted names, or positions in a displayed list. Check the operation, target and requested fields under the item-store lock. Preserve recognized earlier prohibitions until corrected. Verify returned IDs, status and dates, report partial counts and build explicit change confirmations from store evidence. Count distinct creations and distinguish saved tasks from scheduled reminders. [Intent tests](tests/server/test_phase4_intent.py) and [failure reporting](tests/server/test_agent_tool_failure_reporting.py)

### Recovery and cloud reliability

- [x] **Keep progress across interruptions.** The chat client retains the original messages and request identity for up to 24 hours, falling back to session storage if needed. API clients resend identical messages with the same request and conversation IDs. Retry can use the selected model. A changed time zone or relevant local date invalidates earlier findings. Legacy clients may have only a request ID. Conversation IDs provide scope, not authentication. [Client retry](frontend/src/lib/chat-retry.ts)
- [x] **Record completed and unfinished work locally.** Store minimal outcomes for up to 64 reads and 64 actions per request, with uncertain status before dispatch. Retain up to 32 eligible web results, 32 unfinished lookup descriptions and 32 confirmed item receipts per request. Recovery entries expire after 24 hours with lazy cleanup. Keep the original objective in the client request and exclude hidden reasoning from these records. [Workflow tests](tests/server/test_phase4_workflow.py)
- [x] **Reuse evidence safely.** Restore up to eight eligible web calls through current tool permissions. Cache-only replay never silently contacts a site. Exclude failed, oversized, unknown, flagged and detected sensitive results. Filter sensitive lookup arguments on a best-effort basis. Return bounded, clearly labeled excerpts and confirmed receipts on partial failure. Retry missing work after restart or a model switch. [Checkpoint tests](tests/server/test_research_checkpoint.py)
- [x] **Avoid duplicate actions.** Check historical item receipts against current state where possible. Preserve creation keys, reject conflicting retries and block blind replay of other actions. If an external effect is uncertain, tell the user to check the service. A workflow checkpoint records an outcome, while an integration needs its own support to verify or resume an external operation. [Action receipt tests](tests/server/test_phase4_action_receipts.py)
- [x] **Bound waiting and provider retries.** Streaming and non-streaming agent requests share a configurable deadline of 120 seconds by default and 300 seconds in the Friday configuration. The web tool allows 100 seconds. Supported cloud SDKs use a 90-second call timeout with hidden retries disabled. The native agent allows one short retry for eligible HTTP 429 or 503 responses and honors cancellation. A configured compatible fallback can continue with the same evidence. [Provider retry tests](tests/agents/test_phase4_provider_retry.py) and [fallback tests](tests/engine/test_configured_fallbacks.py)
- [x] **Report interruptions.** Keep retry available for unfinished steps, missing sources and unverifiable actions. Release the agent when cancelled and prevent later steps. An already dispatched call can still finish. Report context-limit errors and partial results without raw provider errors. Tool-step diagnostics record timing and coarse outcomes without arguments or result contents. [Cancellation tests](tests/agents/test_phase4_tool_cancellation.py) and [composer tests](frontend/src/components/Chat/InputArea.retry.test.tsx)

**Completion checks.** The isolated API scenarios exercise mixed successful and failed research, timeout, restart, model changes, incomplete answers, protected retries and uncertain actions. The [live cloud suite](tests/server/test_phase3_live_cloud.py) covers title-only capture, follow-ups, correction after compression, ambiguous titles, negation, recall, a link followed by a task and a simulated primary outage with a live fallback. The pages and personal data in these scenarios are synthetic.

**Validation at closure.** The combined backend regression run passed 656 tests. All 163 frontend tests passed, and TypeScript passed. Separate runs passed all nine Groq scenarios and 22 cloud setup and endpoint checks, some of which overlap with the regression run. A live NVIDIA test switched from a degraded Ultra deployment to Super. The new Super default also created and completed one synthetic task across two chat turns. The [endpoint checks](tests/engine/test_cloud_endpoints.py) now probe every NIM model in the shipped automatic fallback list. They do not check every manual choice.

**Limits.** Recognized English patterns and lexical matching can miss other phrasing. A successful page read cannot establish that every claim on that page is true. Retry is explicit and requires the original request. There is no unattended job runner or universal replay of integrations. The original website timeout remains undiagnosed. Phase V adds searchable long-term memory. Phase VI extends action coverage and visible progress.

## 5. Personal memory, retrieval and preference management — prototype milestone complete

The native chat prototype now uses a local, server-managed personal history. The [memory guide](CONTEXT_AND_MEMORY.md#phase-v--build-searchable-personal-history) covers setup, examples, API scope, privacy and evaluation. All four opt-ins start off in a new profile.

- [x] 5.1 — Store stable IDs, source references, dates and trust in scoped SQLite records. Import eligible legacy facts atomically and keep confirmed preferences across restarts. [Storage tests](tests/memory/test_personal_store.py)
- [x] 5.2 — Collect deduplicated suggestions from eligible user statements after chat. Report standalone saves from the actual database result. Expire unconfirmed suggestions after 30 days. [Capture tests](tests/memory/test_personal_capture.py)
- [x] 5.3 — Index text with FTS5 and optionally index shared records with cloud embeddings. Fall back to local text search on provider failure. [Search tests](tests/memory/test_personal_search.py)
- [x] 5.4 — Link records to people, events, decisions, tasks and projects by ID. Limit traversal to one hop and ask about ambiguous names. [Relationship tests](tests/memory/test_personal_relationships.py)
- [x] 5.5 — Keep correction history, resolve dated lookups against validity intervals and ask about conflicting values for recognized subjects. [Timeline tests](tests/memory/test_personal_timeline.py)
- [x] 5.6 — Build daily through yearly counts and linked highlights on demand. Invalidate affected cached periods after changes. [Summary tests](tests/memory/test_personal_summaries.py)
- [x] 5.7 — Rank text, semantic and linked evidence within a prompt budget. Require confirmation, individual sharing and profile consent for cloud chat. [Recall tests](tests/memory/test_personal_recall.py)
- [x] 5.8 — Manage capture, sharing, sources, corrections, exclusions and forgetting from Settings and the API. Clear derived evidence and tracked research checkpoints when appropriate. [Control tests](tests/memory/test_personal_controls.py)
- [x] 5.9 — Evaluate 14, 182 and 365 days of synthetic history, including ambiguity, missing evidence, privacy, corrections, an embedding outage and simulated model failover. [Evaluation tests](tests/memory/test_personal_evaluation.py)

**Verification.** In the [offline evaluation](CONTEXT_AND_MEMORY.md#phase-v-offline-evaluation), ranked retrieval found all six expected records in the first five results at each history size. The full-text baseline found four. The checked outputs contained no planted stale or unauthorized markers. The direct answers correctly abstained in all 15 missing-evidence trials.

The milestone run passed 799 selected backend tests across 47 files, including 30 Phase V tests. The legacy document-search checks ran with the Rust extension built locally. The personal-memory checks also passed without that extension. All 166 frontend tests and the TypeScript check passed. A separate API walkthrough verified private saves, corrections, recall after restart, summaries and forgetting.

**Limits.** The service assumes a single user. Capture uses English patterns. Creating links and selecting project or conversation scopes require API calls. Deleting a record cannot erase the user's original messages or retract data already sent to providers. The benchmark uses simulated embeddings and fixed questions. Live memory-provider behavior and installed desktop builds still need validation.

## 6. Unify Friday's existing features — prototype milestone complete

The default native agent can capture an item, check the saved record, then show a personalized brief and a reminder preview in one request. Try “Capture task: Submit internship review tomorrow, then show my morning brief and reminders”. The preview sends nothing. If part of the report is unavailable, Friday shows the confirmed parts and identifies what failed.

### Records and recovery

- [x] 6.1 — Match independent saves on a protected retry even if the model changes their order. Reject mismatched or missing originals. [Retry tests](tests/server/test_phase6_retry.py)
- [x] 6.2 — Check item versions and store retry receipts atomically for updates and deletions. [Change tests](tests/server/test_phase6_changes.py)
- [x] 6.3 — Send those checks from Today, verify responses and refresh after a conflict. [Today tests](frontend/src/pages/TodayPage.test.tsx)
- [x] 6.4 — Recognize a keyed recording before repeating transcription or extraction. [Voice tests](tests/capture/test_phase6_voice.py)
- [x] 6.5 — Share the configured item database across chat, Today, capture, reports, reminders, memory links and routines. Test two independent databases. [Store tests](tests/server/test_phase6_stores.py)

### Delivery and daily workflows

- [x] 6.6 — Record keyed reminder attempts before sending. Preserve confirmed channels and distinguish skipped, partial and unconfirmed delivery. [Delivery tests](tests/reminders/test_phase6_delivery.py)
- [x] 6.7 — Guard each scheduled digest and accepted routine against duplicate delivery after a restart. Hold uncertain attempts for inspection.
- [x] 6.8 — Show the morning brief, reminder preview, unread notifications and pending routines in chat. Report failures independently. [Report tests](tests/server/test_phase6_reports.py)
- [x] 6.9 — Verify a single explicit capture by ID before running any requested reports. Ask for clarification on unsupported dates or follow-ups. [Capture tests](tests/server/test_phase6_capture.py)
- [x] 6.10 — Explain what works here, elsewhere and after setup using the running configuration and memory settings. [Capability tests](tests/server/test_phase6_capabilities.py)

### Progress and consistency

- [x] 6.11 — Send known operation names in streaming progress events without including item arguments. Ask compatible proxies to avoid buffering. [Event tests](tests/server/test_phase6_progress.py)
- [x] 6.12 — Show live activity and retain a step summary in the transcript, including reused, failed and unconfirmed steps. [Chat rendering test](frontend/src/components/Chat/ToolProgress.test.tsx)
- [x] 6.13 — Apply brief preferences together. Reject conflicting changes and distinguish “with” from “without”. [Preference tests](tests/reports/test_phase6_preferences.py)
- [x] 6.14 — Count identified brief requests once and protect later routine decisions from stale retries. [Routine tests](tests/server/test_phase6_routines.py)
- [x] 6.15 — Verify the server's response before Today confirms preference changes, read notifications or routine decisions.
- [x] 6.16 — Select eligible deadlines before display limits so completed history cannot hide active work. [History test](tests/reports/test_phase6_history.py)
- [x] 6.17 — Prioritize active items in Today, preserve in-progress status and exclude archived records. General item search still includes the archive.
- [x] 6.18 — Keep historical receipts when generated workflow descriptions change. Preserve caller instructions, prior turns and memory evidence in the retry comparison. [Receipt tests](tests/server/test_phase4_action_receipts.py)

**Verification.** The milestone run passed 860 selected backend tests, all 171 frontend tests and TypeScript checking. See the [testing guide](test.md#phase-vi-workflows). The web test fed a controlled stream through the chat client and rendered messages in a simulated browser. It checked activity before the answer and results after reloading the transcript. Fast calls can finish before a person sees a live event. The saved summary makes the outcome visible afterward. The cause of the original web observation remains unknown.

**Limits.** Direct commands recognize a limited set of English phrases. Today displays up to 1,000 saved items. Delivery checks used simulated channels. A missing response can still require inspecting the destination. Older records without attempt ownership, unkeyed requests and independent recordings have weaker retry protection. Custom tools and prompts, real cloud providers, microphone input, email, Telegram and installed desktop builds need separate validation.

## 7. Proactive assistance and learning — prototype milestone complete

Friday offers suggestions from active deadlines, completed work that needs a portfolio update and patterns in recent saves or brief requests. Suggestions use local records. Reviewing one never sends a message or approves a schedule.

### Learning and consent

- [x] 7.1 — Save per-database controls for learning, suggestions, quiet hours and scheduled delivery. Pausing learning preserves existing decisions. [Preference tests](tests/learning/test_phase7_assistance.py)
- [x] 7.2 — Let users choose a daily time or one weekday and time. Only supported, confirmed reminders can run. [Schedule tests](tests/reminders/test_phase7_schedule.py)
- [x] 7.3 — Use three recent saves of one type or three explicit brief requests in a 30-day window. Suggest a weekly time only when those events fall on three distinct dates with the same weekday. Preserve approvals and rejections. [Evidence tests](tests/learning/test_phase7_evidence.py)
- [x] 7.4 — Check quiet hours and pauses before claiming work and check again before delivery. Recheck the routine decision after the claim.
- [x] 7.5 — Record scheduled attempts before delivery and distinguish confirmed channels, partial delivery, skips and missing confirmation. [Activity tests](tests/reminders/test_phase7_activity.py)

### Suggestions and controls

- [x] 7.6 — Offer at most three suggestions with reasons and source IDs. Snooze until tomorrow or hide a signal without changing its source. [Suggestion tests](tests/learning/test_phase7_suggestions.py)
- [x] 7.7 — Provide settings, activity and feedback through the server with version checks and database isolation. [API tests](tests/server/test_phase7_assistance.py)
- [x] 7.8 — Answer “What do you suggest today?” and “Show my reminder activity” directly from local records in native chat. [Chat tests](tests/server/test_phase7_chat.py)
- [x] 7.9 — Link suggestions to their records in Today and check feedback receipts. [Today tests](frontend/src/pages/TodayPage.test.tsx)
- [x] 7.10 — Expose learning, categories, look-ahead days, quiet hours and reminder pause in Today. Verify each saved setting.
- [x] 7.11 — Review, edit, approve, dismiss or stop routines in Today. Display the confirmed time.
- [x] 7.12 — Show the scheduler's current state and the ten most recent scheduled attempts separately. [Today controls](frontend/src/pages/AssistancePanel.tsx)

### Recovery and verification

- [x] 7.13 — Guard against a delayed approval from an older client reversing a newer rejection.
- [x] 7.14 — Prioritize upcoming deadlines, reserve space for other categories and test with 1,500 overdue records.
- [x] 7.15 — Offer a count in empty chat without fetching titles. Let the user hide it for the rest of the server day in that browser. [Notice test](frontend/src/components/Chat/SuggestionNotice.test.tsx)
- [x] 7.16 — Reload a proposed routine before focusing it when another client created it.
- [x] 7.17 — Exercise repeated requests, a retry, schedule approval, quiet hours, partial delivery, restart and revocation together. [Workflow test](tests/server/test_phase7_workflow.py)

**Verification.** The broader regression run passed 882 backend tests. A separate focused run passed all 23 Phase VII tests, including the restart workflow. The two runs overlap. All 177 frontend tests, TypeScript checking and the production web build passed. Vite reported large chunks and a redundant dynamic import of the analytics module. The [test guide](test.md#phase-vii-workflows) lists the focused checks. The simulated delivery confirmed the web channel, left Telegram unconfirmed, prevented duplicate delivery and respected a later stop.

**Limits.** The server needs to be running. Schedules use the server's local clock. A quiet window can defer delivery until later that day. Missed days are not replayed. An in-flight send may finish after a pause. Routine learning covers built-in item saves and recognized English brief requests. It does not infer free-form automations. Tests used temporary databases, simulated channels and a browser test environment. Live delivery and packaged desktop behavior remain unverified.

Phase VIII builds on these permission and reporting checks.

## 8. Specialized agent delegation — prototype milestone complete

Friday owns the request and verifies the result. Four read-only specialists handle a limited set of English planning, portfolio and opportunity reviews. For example, **Prepare my weekly review** checks active work and completed portfolio items, then proposes sessions. It leaves Today and reminders unchanged.

### Choosing and checking the work

- [x] 8.1 — Recognize supported objectives, time horizons, session counts and supplied links. Ask for clarification when an explicit delegation is ambiguous. [Routing tests](tests/agents/test_phase8_routing.py)
- [x] 8.2 — Grant one read per assigned source through the existing tool executor. Validate the returned arguments and expose only the item fields needed for the review. [Source tests](tests/agents/test_phase8_sources.py)
- [x] 8.3 — Rank workload, flag completed milestones awaiting portfolio updates and propose one to seven sessions. Report crowded days and work outside the plan. [Planning tests](tests/agents/test_phase8_planning.py)
- [x] 8.4 — Let the model pick numbered excerpts from up to three supplied links without receiving tool access, Today records or chat history. Fall back to direct quotes. [Research tests](tests/agents/test_phase8_research.py)
- [x] 8.5 — Check record IDs, coverage, dates, capacity and citation indexes against source evidence before presenting results. [Verification tests](tests/agents/test_phase8_verification.py)
- [x] 8.6 — Run only the required specialists, honor cancellation, preserve independent results and withhold plans missing required reads. [Coordinator tests](tests/agents/test_phase8_coordinator.py)

### Chat and recovery

- [x] 8.7 — Route supported requests through native chat, skip unrelated memory retrieval and report specialist outcomes in both JSON and streaming responses. [API tests](tests/server/test_phase8_chat.py)
- [x] 8.8 — Retry after a server restart with fresh Today records and eligible page results. Check permissions again and reject reuse in another conversation. [Recovery tests](tests/server/test_phase8_recovery.py)
- [x] 8.9 — Describe the configured specialists, required tools and cloud input in the capability API and chat. [Capability tests](tests/server/test_phase8_capabilities.py)
- [x] 8.10 — Show specialist status separately from tool calls and preserve partial and interrupted outcomes in chat history. [Web tests](frontend/src/components/Chat/ToolProgress.test.tsx)
- [x] 8.11 — Bound optional passage selection to 15 seconds or less and return evidence if the provider stalls. Verify that the next turn works. [Timeout tests](tests/server/test_phase8_deadlines.py)
- [x] 8.12 — Compare consistent YYYY-MM-DD deadlines in the excerpts, flag expired dates and exclude conflicting dates from scheduling.
- [x] 8.13 — Carry the planning horizon through consecutive session revisions. Ask before reusing earlier links.
- [x] 8.14 — Skip model selection for an entire batch when the existing detector flags personal data or secrets in excerpts.
- [x] 8.15 — Preserve exact URLs, including punctuation and query commas, through repeated confirmations. Clarify competing instructions about which links to use.
- [x] 8.16 — Use the same reporting reserve in both chat modes, up to two seconds or 20% of the request timeout, whichever is smaller.
- [x] 8.17 — Explain tool rate limits using the executor's retry delay. Keep completed work, avoid automatic retries and verify that a later retry succeeds in [chat tests](tests/server/test_phase8_chat.py).

**Verification.** The broader regression run passed 968 backend tests. Fourteen additional rate-limiter cases required the unavailable native Rust extension and were skipped. The focused runs passed all 67 Phase VIII checks and 73 memory checks, including the final concurrent-reader test. These runs overlap. All 177 frontend tests, TypeScript checking and the production web build passed. Vite warned about large chunks and a redundant dynamic analytics import. The [test guide](test.md#phase-viii-workflows) includes a short walkthrough. In the restart test, one of two pages failed. Friday kept the successful page, checked the missing page on retry and removed a newly completed task from the proposed workload.

**Windows memory follow-up.** The broader run exposed a separate race in the legacy JSONL fact store. Three fixes cover atomic replacement during reads, first use of a lock file and failed reads that could look like an empty store. The [fact store tests](tests/memory/test_fact_store.py) cover concurrent access and persistent failures. The personal SQLite schema is unchanged.

**Limits.** The specialists run in sequence and only recommend actions. The workload review checks up to 24 items per status and flags truncated results. The planner has no calendar availability. Web findings cover excerpts and can miss information elsewhere on a page. The privacy detector uses patterns and can miss sensitive text. A provider call already in flight may finish after Friday stops waiting. Automated checks used temporary data, simulated providers and pages, and a browser test environment.

## 9. Conversational planning — implemented for day and week plans

Friday checks recent availability even when the latest request matches a local command. When necessary, the [interpreter](src/openjarvis/agents/specialists/interpretation.py) asks the configured model for a session limit and the user message supporting it. The read-only planner applies validated limits. An unclear limit prompts one question.

The [Phase IX results](friday-next.md) cover 20 baseline examples and synthetic checks on Groq and NIM. See the [test guide](test.md#phase-ix-planning) for the offline and opt-in live suites.

## 10. Contextual follow-ups — implemented for planning and selected workflows

[Working context](src/openjarvis/agents/working_context.py) uses chat timestamps and the active conversation to resolve corrections, session-count answers and item references. [Follow-up checks](test.md#phase-x-follow-ups) cover plan changes, deadlines, reports, portfolio filtering and verified task updates. Live tests used synthetic planning messages on Groq and NIM. Real sites, external delivery and the packaged desktop experience still need validation.

## 11. Clear recommendations in Chat — implemented for local plans and portfolio reviews

Friday turns [verified results](src/openjarvis/agents/specialists/review.py) into an [ordered suggestion](frontend/src/components/Chat/PlanSummary.tsx) with links to Today, reasons, constraints and omitted work. Corrections show changes against the previous suggestion. A separate confirmation saves a recurring session limit privately. [Phase XI checks](test.md#phase-xi-reviews-in-chat) cover read-only revisions, item links, streaming and preference confirmation.

## 12. Live tool catalog — implemented for native Chat

The [catalog](src/openjarvis/tools/catalog.py) supplies Chat, function schemas and [runtime discovery](src/openjarvis/server/capabilities.py). The model can choose a newly attached tool by its purpose without a routing rule. The executor checks live bindings and permissions again before running a call. [Phase XII tests](test.md#phase-xii-tool-choice) cover disabled tools, revoked permissions, read-only access, untrusted content and nested skill steps. Connecting new services and importing repositories remain separate phases.

## 13. Read-only Gmail and Notion in Chat

[Source controls](frontend/src/pages/ChatSourceAccess.tsx) limit indexing to selected Gmail labels and Notion pages or data sources. [Search](src/openjarvis/tools/connected_search.py) reads local snapshots, checks grants again before returning results and supplies verified links. Optional model summaries use a separate turn without tools. [Verification](test.md#phase-xiii-connected-sources) covers selection, account changes, blocked writes and disconnects.

## 14. GitHub skills in native Chat

The [review screen](frontend/src/components/SkillReview.tsx) presents a pinned document and its detected requirements. An [approved skill](src/openjarvis/skills/repository.py) joins the live catalog and can be selected by purpose. The [local library](src/openjarvis/server/repository_skills.py) retains one previous revision. [Verification](test.md#phase-xiv-github-skills) covers the review lifecycle, a new domain, safe arithmetic and isolated guide responses. External applications and executable adapters remain in Phase XV.

## 15. Reviewed tool execution in Chat

[Skills](frontend/src/components/SkillConnections.tsx) grants four independent reads for one server session. [Source checks](src/openjarvis/skills/approved_sources.py) bind public links to the current question and verify the Sellbird dashboard before using its agent token. The [isolated worker](deploy/skill-runtime/worker.py) uses offline inputs. The [LearnHarness companion](src/openjarvis/skills/learnharness) exports selected summaries. [Tests](test.md#phase-xv-tool-execution) cover revocation, denied nested calls, failed checks, cancellation, bounded protocol responses and Chat answers. Real upstream execution still needs verification with Docker and the installed apps.

## 16. Combine connected sources, a work plan and a reviewed reply

The [workflow interpreter](src/openjarvis/agents/specialists/connected_intent.py) handles explicit and inferred combinations. The [coordinator](src/openjarvis/agents/specialists/connected.py) checks each source through the catalog, adds review work to the local plan and prepares a reply from verified message details. The [Chat preview](frontend/src/components/Chat/ReplyPreview.tsx) supports editing, choosing a recipient from matched messages, approving locally, discarding and saving to Gmail. The [approval service](src/openjarvis/agents/specialists/replies.py) checks separate session consent, revalidates the original and journals each attempted write. [Verification](test.md#phase-xvi-connected-plans-and-replies) keeps real Gmail writes outside the automated suite.

## 17. Verify conversation and tool behavior before release

The [release suite](tests/release) runs the 20 planning baselines and 50 additional conversations through native Chat. It inspects actual tool calls, source access, session IDs and dates, local records, reply previews, memory and traces. [Release checks](test.md#phase-xvii-release-verification) cover both transports, independent provider budgets, latency and usage comparisons, and the seven-day web and installed Windows review. The initial offline runs passed after fixes. Full provider runs and client observations remain open.

## Working practice

Implement one focused change at a time, run checks appropriate to that change, and commit it separately so it can be reviewed or reverted. Update this document as acceptance criteria are completed or the roadmap changes. Cloud-model and desktop smoke tests remain distinct from mocked tests.
