# Friday's agent architecture roadmap

This document records the eight-phase working roadmap discussed for Friday's cloud-first personal assistant. The later phases are directional and may change as the product vision develops. [JOURNEY.md](JOURNEY.md) records the project's history; [PLAN.md](PLAN.md) describes the original product scope. A checked item refers to implemented and tested paths, not a guarantee for every agent, integration, or deployment.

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

On 14 December 2026, the user reported successful web-app checks for basic chat, task creation and retrieval, multiple task creation, a negated request, and Today item persistence, filters, status changes, portfolio update and removal. Tool progress was not observed; its visibility remains unverified. The model/provider and detailed substeps were not recorded; see [test.md](test.md).

The Phase III regression run passed 124 tests, with three opt-in cloud tests skipped in that run. A separate live run passed all three Groq `openai/gpt-oss-20b` scenarios: a task followed up across turns, clarification for duplicate titles, and a negated update. These use synthetic items and isolated databases. Scripted API tests also cover chat/Today shared storage and retry in streaming and non-streaming modes. The live checks do not establish general model reliability, UI progress visibility or installed desktop behavior.

## 4. Context management and multi-step reasoning — in progress

Preserve the user's original objective, relevant prior turns, active entities and unresolved questions across links and follow-ups. Plan dependent steps when needed, verify each result, and protect important instructions when compressing context. Keep simple requests lightweight.

Phases IV and V share a [context and memory design](CONTEXT_AND_MEMORY.md). Build the context selection and recovery behavior against existing sources first. Phase V will add long-term sources through the same selection process.

- [ ] Track the active objective, constraints, selected entities and unresolved questions per conversation. Preserve them through link lookups, tool calls and context compression.
- [x] Preserve the complete current request during link lookup. The native agent executes the lookup through its tool executor and can continue to subsequent tools with the original request and conversation history. Retrieved content is sent as tool output and capped. General context compression remains open.
- [x] Validate the link-then-task path with a live Groq model and synthetic website content in an isolated item database. This does not validate live website availability or other providers.
- [x] Preserve the full current user request in the native agent's ordinary tool loop when its estimated context budget is exceeded. A provider may still reject an oversized request; history compression remains open.
- [x] When the native agent exceeds its estimated prompt budget, shorten older long tool outputs before user instructions, retain their tool-call IDs and mark them as truncated. If user instructions and remaining context still exceed the estimate, provider limits may still be reached.
- [x] Under the same budget pressure, shorten assistant prose before user messages, retaining its beginning and end and leaving tool-call turns intact. Older answers are shortened first; a long latest answer may also be shortened, with its closing question retained where possible. Truncation is marked; details in the middle may still be lost, so general context tracking and compression remain open.
- [x] Provide a bounded, request-scoped conversation-history tool for inspecting or searching original user and assistant messages after shortening. Clear it after each run, respect tool limits, and automatically retrieve a narrow class of explicit questions. A synthetic live cloud test retrieved an omitted detail. General semantic recall and unbounded histories remain Phase V work.
- [x] For clearly informational requests, shorten selected older user messages under prompt pressure while preserving the first objective, recent turns and recognizable constraints. Original messages remain searchable, and writes are blocked during that run. Action requests still preserve older user messages and can exceed a provider's context limit.
- [x] Add an opt-in live cloud test for correcting a task selection after a long assistant response. One initial run failed to update the intended task; four subsequent runs passed. The cause of the initial failure was not captured, so this does not establish reliable general correction handling.
- [x] Explain recognized model context-limit errors in streamed and non-streamed agent chat, including common cloud HTTP 400/413 messages, without exposing raw provider errors. Warn that earlier actions may still have completed. This does not yet compress general conversation history or classify every provider's error.
- [ ] Keep quick task capture lightweight. Offer optional details after a title-only save. Ask before acting if the missing detail changes the target or outcome, such as a reminder with no known deadline.
- [x] Give the item tool model guidance to save a clear title without inventing a deadline, offer optional details and clarify an unknown deadline needed by another action. A live Groq test saved a title-only task without a due date. This is model guidance, not a guarantee that every model will ask appropriately.
- [x] For a narrowly recognized title-only capture, reject a mismatched title, invented deadline or other unsupported details before saving. More complex requests continue through normal interpretation.
- [x] After a confirmed simple title-only capture, offer optional deadline or notes unless the response already asks about details.
- [x] For a bare first-turn request to be reminded before a deadline, ask for the task and deadline while explaining that chat does not yet schedule a specific reminder. Requests with prior context or custom instructions remain on the agent path.
- [x] Ask for a title or ID before a narrowly recognized bare item-change request such as “mark it done” when there is no earlier user turn. Ordinary follow-ups with prior user context continue to the agent; general reference resolution remains open.
- [x] Ask for a title before a bare first-turn “save my task” and ask for a target for a bare “mark my task done” or “delete the project”. Prior conversation, caller instructions and custom agent prompts continue through the normal agent path.
- [x] Bind a narrowly recognized bare item follow-up to the item IDs in the immediately preceding assistant answer; multiple candidates require clarification. Preserve narrowly expressed prior prohibitions on a particular item ID until a later explicit correction. General intent and reference resolution remain open.
- [ ] Route simple requests to direct lookups without an extra cloud classification call. Combine sources when useful and limit the prompt to relevant, authorized evidence within a token budget.
- [x] Route common first-turn requests to list tasks or ask what is due today or tomorrow through the configured item tool without a model call. Due-date lookup combines open and in-progress items in the requester's time zone. Caller instructions, prior conversation, injected memory and customized agent prompts retain the normal agent path. Broader phrasing and combined-source routing remain open.

- [ ] Extend action verification beyond recognizable claims and match successful operations to the user's actual requested outcome, including unquoted references and intentional multi-item changes.
- [x] Verify the target, operation and status for a narrowly recognized unquoted single-task request. Support explicit multi-task requests by ID and quoted task names, and report partial completion. Other phrasing remains open.
- [ ] Make long, cloud-backed workflows resumable after a timeout, provider error or failed tool call. Persist the original objective, completed steps and usable results, source references, failed or unfinished steps, and action outcomes at appropriate checkpoints. Show the user what is known and offer to resume from the last reliable checkpoint instead of starting the entire workflow over.
- [x] On a keyed retry with identical messages, restore eligible completed built-in web lookups from an earlier attempt, including after server restart, a recorded item action or an explicit model change. The local item database retains up to 32 bounded results per request for 24 hours of reuse; expired entries are removed lazily on later checkpoint writes. Replay of up to eight calls uses the normal tool security gates and never makes a fresh web call when its checkpoint is missing. Failed, unknown, oversized, injection-flagged and automatically detected sensitive results are not saved. Sensitive search arguments are not retained when automatically detected; detection is best-effort. This restores web findings, not arbitrary workflow steps.
- [x] Record safe descriptions of failed web lookups without saving raw provider errors, so an identical retry can see unfinished research and decide whether to retry it. Completed web research on a later retry can itself be checkpointed for a further restart. Both records are scoped to the active attempt and expire after 24 hours; sensitive-data detection is best-effort.
- [x] When an agent run has mixed web-tool outcomes, report the failure and retain bounded, clearly marked excerpts from successful, unflagged lookups. Streamed agent requests also return these excerpts on timeout or provider error when the results were received before interruption; non-streaming provider errors include eligible excerpts in the error detail.
- [x] If a streamed retry fails before repeating any tools, show eligible prior web findings for the same request and current attempt. Findings remain explicitly unverified; this is not a general workflow checkpoint or automatic continuation.
- [x] Exercise a mixed research and item-action request through a timeout, server restart and selected-model change. The isolated test restores the completed finding and action receipt, retries the failed lookup and avoids creating a duplicate item.
- [x] Retain up to 32 minimal confirmed item-action receipts per request for 24 hours. On retry, provide historical receipts to the agent and report them on streamed or non-streamed failure. A secured built-in item lookup checks current state before an earlier add or update is counted as presently confirmed; unknown or other tool outcomes still require reconciliation.
- [x] If a provider fails after a built-in item write has completed, report the verified item receipt in streamed and non-streamed errors even on the first attempt. An action still running at interruption remains uncertain; custom item-tool implementations are not treated as verified built-ins.
- [x] Require verified built-in item-store provenance for generic action claims, counted saves and multi-item completion reports. Read-only item calls do not consume the bounded buffer for reporting successful actions after an error.
- [x] Offer an explicit retry using the currently selected model while preserving the original request ID and messages.
- [x] Bind retry findings to the original time zone and, for recognized relative-date requests, local date. A changed context does not reuse earlier findings, while item-write identity remains protected. Existing pre-upgrade requests acquire their time context on their first retry after the upgrade.
- [x] Scope new frontend retry identities to a conversation as well as a request. Existing pending retries and API clients without a conversation ID retain their earlier request-only identity; conversation IDs do not provide authentication.
- [x] Keep a pending chat retry's original 24-hour expiry across repeated retries, including session-only storage. Expired retries are not sent from an open composer.
- [ ] Resume without blindly repeating side effects: reuse verified results where appropriate, retain action identities, and require reconciliation when a prior action's outcome is unknown. Keep recovered context scoped to the conversation and handle sensitive data and retention deliberately. Do not rely on preserving hidden model reasoning.
- [ ] Review request-wide versus per-step timeouts and bounded retries with backoff, and use a configured compatible cloud fallback when appropriate. A model or tool failure should not erase useful progress; if recovery is unavailable, return the partial results and explain what remains unfinished. Test interruption, restart, transient provider failure and mixed tool success end to end.
- [x] Test configured model fallback within the native agent after a successful tool call using synthetic providers: the fallback receives the original request and tool result, and the tool is not executed again. This does not demonstrate durable resume after a restart or fallback compatibility across real providers.
- [x] Retry one native-agent model call on HTTP 429 or 503 after a short bounded delay, respecting cancellation and declining long or unparseable Retry-After values. Underlying provider SDKs may have their own retry policies; this does not retry tools or establish a general workflow resume.
- [x] Make the overall agent-stream timeout configurable, retaining a 120-second default and allowing 300 seconds in the checked-in Friday configuration. Timeout cancellation and uncertain-action warnings remain in place.
- [x] Increase the web-tool executor deadline to 100 seconds so its 60-second Firecrawl attempt and 30-second local fallback can finish within the overall chat deadline. Slow providers can still exceed the overall deadline or exhaust their own quotas.
- [x] Stop waiting promptly when a tool call is cancelled, and do not begin another model step. A tool that already started may still finish, so its outcome is treated as unknown and retry safeguards remain in force.
- [x] When the agent reaches its step limit without a final answer, report the request as unfinished instead of presenting pre-tool text as a completed answer. Include confirmed built-in item receipts and eligible web excerpts when available; a further request may still be needed.
- [x] Log tool-step elapsed time and coarse executor outcomes without logging tool arguments, results or exception messages in those diagnostic lines. Other application logs have separate policies.
- [x] Bound individual OpenAI, Anthropic, OpenRouter, AtlasCloud, MiniMax, DeepSeek and Groq SDK calls to 90 seconds and disable hidden SDK retries. The native agent performs its own limited retry for selected transient errors; direct chat does not gain that retry. Other provider paths and an already-running synchronous call still have different cancellation behavior.

The agent-backed chat stream has a configurable overall timeout. Retry can restore eligible web findings and historical item receipts, but it does not resume arbitrary integrations or preserve hidden reasoning. Either the application deadline, a provider limit, a tool or the network could contribute to a timeout; the cause of the user's reported request has not been established.

Recent automated regression runs passed 168 cloud-provider and fallback tests and 98 API, clarification, retry and item-selection tests. These include mocked providers and isolated databases; they do not prove all live models, user phrasings or desktop builds behave reliably.

**Completion check.** Test a follow-up after a link, a corrected instruction after compression and a mixed-success research request interrupted by a timeout. After restart, Friday should retain the objective and valid findings, resume unfinished work and avoid repeating uncertain writes.

## 5. Personal memory, retrieval and preference management — planned

Make memory behavior and controls explicit and server-authoritative. Retrieve relevant, trusted context; support inspection, correction and deletion; prevent outdated facts from resurfacing. Treat cloud transmission and automatic fact extraction as visible choices.

Follow the [nine implementation steps and evaluation plan](CONTEXT_AND_MEMORY.md). Enforce privacy and scope from the first step, including when switching cloud providers.

- [ ] 5.1 — Introduce stable IDs, provenance and retention rules for local memory. Preserve existing items and trusted facts.
- [ ] 5.2 — Extract and deduplicate useful facts and events in the background when enabled.
- [ ] 5.3 — Combine indexed text search with optional semantic search. Preserve local lookup during cloud outages.
- [ ] 5.4 — Link people, events, projects, tasks and decisions without forcing each record into a single category.
- [ ] 5.5 — Track changes over time, resolve conflicting evidence and distinguish current facts from historical ones.
- [ ] 5.6 — Build incremental daily through yearly summaries with references to underlying records.
- [ ] 5.7 — Rank a limited set of relevant memories by evidence, time, relationships and trust.
- [ ] 5.8 — Provide inspection, correction, deletion and sharing controls that also cover derived records.
- [ ] 5.9 — Evaluate two weeks, six months and one year of synthetic history for accuracy, latency, cloud usage and privacy.

**Completion check.** Friday should retrieve older relevant facts, distinguish same-name entities, respect corrections and deletion, and say when evidence is missing. Verify bounded prompt size and continuity across model changes.

## 6. Unify Friday's existing features — planned

Connect supported items, briefs, reminders, capture and other configured capabilities into coherent assistant workflows. Distinguish features available in chat from those available elsewhere or requiring setup.

- [ ] Extend recovery, verification, idempotency and ambiguity handling to applicable action paths, and improve reconciliation when the order of model-generated actions changes. Earlier retry records without an attempt owner have weaker protection; users should check results before retrying.
- [ ] Represent progress and incomplete results across supported integrations, and investigate the user's report that tool progress was not visible in web chat.

## 7. Proactive assistance and learning — planned

Use relevant events and repeated behavior to offer useful suggestions at the right time. Respect user preferences and existing approval decisions; distinguish proposals, attempts and completed actions.

## 8. Specialized agent delegation — planned

Delegate suitable, inspectable work to specialist agents, preserving the objective, context, permissions and verified outcomes. Keep Friday responsible for reporting results and unresolved work.

## Working practice

Implement one focused change at a time, run checks appropriate to that change, and commit it separately so it can be reviewed or reverted. Update this document as acceptance criteria are completed or the roadmap changes. Cloud-model and desktop smoke tests remain distinct from mocked tests.
