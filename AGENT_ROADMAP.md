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
- [x] Offer an explicit chat retry after an interrupted or uncertain request, preserving its request ID and original model input within the browser session.
- [x] For item creations tracked with the current request ID format, reject changed details at the same position on retry; preserve compatibility with the earlier retry key for unchanged items.
- [x] Once an item creation has been recorded for a request, prevent a later attempt from introducing additional item creations; report that the new action was not performed.
- [x] On keyed agent-chat retries, block action tools whose prior outcomes cannot be verified; permit selected built-in reads and protected item creation. Report blocked work to the user.
- [x] Allow a replacement attempt to proceed if no action was recorded, while preventing an older attempt from starting an action after ownership changes.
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

## 4. Context management and multi-step reasoning — planned

Preserve the user's original objective, relevant prior turns, active entities and unresolved questions across links and follow-ups. Plan dependent steps when needed, verify each result, and protect important instructions when compressing context. Keep simple requests lightweight.

Product question from web testing: when a user asks to create a task with only a title, consider when Friday should create it immediately and when it should ask for useful missing context, such as a description or deadline. Avoid requiring extra details for every simple request. Evaluate this behavior with realistic, multi-turn assistant scenarios alongside the action-safety checks.

- [ ] Extend action verification beyond recognizable claims and match successful operations to the user's actual requested outcome, including unquoted references and intentional multi-item changes.
- [ ] Make long, cloud-backed workflows resumable after a timeout, provider error or failed tool call. Persist the original objective, completed steps and usable results, source references, failed or unfinished steps, and action outcomes at appropriate checkpoints. Show the user what is known and offer to resume from the last reliable checkpoint instead of starting the entire workflow over.
- [ ] Resume without blindly repeating side effects: reuse verified results where appropriate, retain action identities, and require reconciliation when a prior action's outcome is unknown. Keep recovered context scoped to the conversation and handle sensitive data and retention deliberately. Do not rely on preserving hidden model reasoning.
- [ ] Review request-wide versus per-step timeouts and bounded retries with backoff, and use a configured compatible cloud fallback when appropriate. A model or tool failure should not erase useful progress; if recovery is unavailable, return the partial results and explain what remains unfinished. Test interruption, restart, transient provider failure and mixed tool success end to end.

The current agent-backed chat stream has a 120-second overall timeout, and chat retry retains the original request rather than resuming a general multi-tool workflow from a durable checkpoint. Either the application deadline, a provider limit, a tool or the network could contribute to a timeout; the cause of the user's reported request has not been established. Resume and cloud fallback across an interrupted workflow are planned, not implemented guarantees.

## 5. Personal memory, retrieval and preference management — planned

Make memory behavior and controls explicit and server-authoritative. Retrieve relevant, trusted context; support inspection, correction and deletion; prevent outdated facts from resurfacing. Treat cloud transmission and automatic fact extraction as visible choices.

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
