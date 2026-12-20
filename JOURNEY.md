# Friday's journey

This is a living record of why Friday exists, how its direction has changed, and what we have learned while building it. [PLAN.md](PLAN.md) records the original scope and current direction, [AGENT_ROADMAP.md](AGENT_ROADMAP.md) tracks delivery, and [README.md](README.md) explains how to run the project.

## Where we started

Friday began with [OpenJarvis](https://github.com/open-jarvis/OpenJarvis), an open-source framework for personal AI. It provided a substantial foundation, including model engines, agents, tools, memory primitives, integrations, and a desktop application. Friday builds on that work and retains its upstream attribution.

The goal for this project became a personal assistant that stays useful alongside its owner during everyday work and learning. The early product plan, initially described as a “Second Me” assistant, focused on remembering projects, hackathons, tasks, deadlines, and achievements, and making that information useful through capture, reminders, and briefings.

The owner does not have the hardware to run capable local models and wants a cloud-first assistant that can use accessible cloud providers. The initial plan selected NVIDIA NIM and left room for other providers. Running the assistant's application and storing its data can still happen locally without requiring a local language model.

## The initial plan

The first version was organized around a few practical workflows:

- Capture an idea, project, deadline, or achievement through voice or text, with Telegram as an alternative channel.
- Store and search personal items with dates, status, and notes.
- Check upcoming deadlines and items needing a resume or portfolio update, then deliver reminders through configured channels.
- Generate a personalized morning brief and remember which sections the user wants.
- Notice repeated actions and propose routines that the user can accept or reject.
- Use swappable cloud inference and test the backend.

The plan deferred finance tracking, achievement prompts, grounded career and workload discussions, and schedule generation. Portfolio and resume export were outside the first version. Those boundaries remain recorded in [PLAN.md](PLAN.md), though future product discussions can revisit them.

## How the work developed

Friday's early work added an item store, quick capture, reminders, reports, repetition tracking, prompt templates, server routes, and a frontend. The interface later developed into the current transit-inspired design, with Chat, Today, Agents, Data Sources, Settings, Dashboard, and Logs.

A subsequent prototype review found that several components existed without being consistently connected to the running system. The work shifted toward making the existing workflows function together:

- Item changes were synchronized with the server, the item tool was enabled in the sample configuration, and date validation and persistence coverage were added.
- Daily reminder checks were attached to the server lifecycle, with recovery after interruptions and delivery through configured adapters.
- Morning briefs, their preferences, and reminder notifications were connected to Today.
- Text capture was connected to the configured model, Windows voice capture was started with the server, and Telegram capture was routed through the connected channel.
- Repetition tracking and accepted daily reminder rules were connected to actual activity.
- Groq discovery, tool calls, configured cloud fallbacks, and desktop server startup were repaired.

Each fix was tested and committed separately so that it could be reviewed or reverted independently. Git history is the detailed record of the changes.

## How the direction changed

The first plan mentioned trying local Whisper before a Deepgram fallback for speech. The owner's cloud-first requirement led to support for cloud-only Deepgram capture as an option. Local model inference remains outside the first-version goal, while inherited optional local capabilities remain in the framework.

The product was renamed Friday throughout the main user-facing application, with updated icons and a desktop setup that clones the Friday repository. OpenJarvis package and storage identifiers were retained where changing them could disrupt existing installations or data.

The first implementation emphasized getting the planned features in place. As we used and reviewed the system, the priority became whether Friday knows those features exist, has the right context, and reliably follows through. The original discussion and schedule-generation ideas remain product choices to revisit, not completed features.

## At the end of Phase I

Friday is a prototype with useful building blocks and several working personal workflows. The owner can configure cloud models, track items, view a brief, and use supported capture and reminder paths. Some features require credentials, operating-system support, a running backend, or explicit configuration. The available experience varies with the startup path and active agent.

An architecture review found that the default agent in the documented setup receives a generic prompt instead of Friday's existing identity and personal-feature instructions. Memory capture and retrieval are disabled in that checked-in configuration. The review also demonstrated gaps in preserving context across a link lookup and in verifying or deduplicating writes. Registered tools and agents should not be confused with capabilities available to a particular chat session.

Phase 1 addressed a cloud reliability issue where NIM streaming errors masked HTTP status codes. The targeted architecture baseline subsequently passed 377 tests with mocked providers. This is useful evidence for the covered paths, but it is not an end-to-end assessment of live cloud providers or all desktop integrations.

## Direction at the start of Phase II

The current direction is to make Friday a coherent personal assistant that understands its identity, knows its available capabilities, retains relevant context, uses tools deliberately, and reports what actually happened. The next phase focuses on identity and capability awareness. Later work will address verified actions, context, personal memory, connected services, and carefully controlled proactive behavior.

The intended model is cloud-first. Cost, availability, provider limits, and the information sent to a provider matter when choosing models and designing memory. Friday should describe what is usable now, what needs setup, and what belongs to a separate workflow.

The owner's fuller vision for Friday's personality, independence, memory, and role in daily life is still to be discussed. The architecture is a working direction rather than a final product specification.

## Maintaining this record

Add short dated updates when the product direction changes or a meaningful milestone is completed. Distinguish implemented behavior, tested behavior, limitations, and proposals. Link to commits, plans, or tests where they help explain a decision.

### 12 December 2026 — identity and capability awareness

The native agent now receives Friday's identity, profile, and time context alongside its tool instructions. The server supplies a runtime capability summary to ordinary chat and exposes the same status at `/v1/capabilities`. It distinguishes chat tools from product features elsewhere and reports the running state of memory and reminder services. The native agent no longer fetches a link through web search when that tool is absent.

The changes were checked with mocked-provider tests, including streaming and non-streaming requests. The full isolated architecture baseline passed 386 tests before the final service-status correction, which passed its own focused tests. Live model answers and the packaged desktop application still need end-to-end verification. Capability information depends on the active server and configuration, and enabled tools may still require credentials or permissions.

### 13 December 2026 — more reliable actions

Phase 3 began with the gap between an agent describing an action and the action actually succeeding. Agent-backed chat now reports tool failures conservatively and displays reported tool outcomes. Repeated identical item creations within one agent run are reused; the item API and Today form also support an idempotency key for retrying the same save across requests. If multiple items have the same title, chat asks for an ID before updating or deleting one.

Chat now preserves streamed event names across network chunks and warns when a request is stopped, times out, fails, or ends without a completion marker. Cancellation prevents queued tools from starting, but cannot necessarily stop an action already running. These fixes were tested and committed independently. Tool outcomes are shown after the agent finishes, not as live progress.

The safeguards have boundaries: the agent's in-run duplicate protection does not cover separately submitted chat requests, and a model can still claim an action without calling a tool. The Today retry key covers that form's item saves, not every capture or integration path. More work is needed for durable chat retries, live progress, broader verification, and end-to-end testing with actual cloud models and the packaged desktop app.

### Agent roadmap and live progress

The original eight-phase architecture roadmap is now recorded in [AGENT_ROADMAP.md](AGENT_ROADMAP.md). Phase 3 remains in progress. Supported agent-backed chat runs now stream request-scoped tool attempts and outcomes while they happen; unfinished attempts are marked unknown if the stream stops. The events omit tool arguments and result contents. Separate chat retries and claims of actions made without tool evidence still need work.

The chat API can now reuse an operation identity for identical item-creation calls across retried requests, and the interface offers an explicit retry after an uncertain outcome. The retry retains its original input and identity within the browser session. For item creations tracked with the current key format, a retry with different details at the same position is rejected, and a later attempt cannot introduce extra item creations after one has been recorded. Changes in action order, other actions, and some earlier retry records remain limitations. Common unsupported item-save claims are also blocked, but action verification remains incomplete.

Keyed agent-chat retries now also block tools whose earlier action outcomes cannot be verified, while permitting selected built-in reads and protected item creation. This favors an explicit unfinished result over repeating an external action; other interfaces and older attempts still need separate recovery work.

A direct cloud smoke test used a synthetic request and Friday's item-tool schema. Groq `openai/gpt-oss-20b` and NIM `nvidia/nemotron-3-ultra-550b-a55b` both returned the expected item-create tool call. The test did not execute the tool or verify the full Friday chat or packaged desktop experience. The network sandbox could not resolve the providers, but the connectivity check and smoke test succeeded when run with network access outside that sandbox.

Follow-up tests used Friday's actual agent-chat path with an isolated temporary database and synthetic requests. Groq saved one item and reused it on retry. An initial NIM run returned HTTP 500 and did not save the item on retry; the cause was not established. A later NIM run showed streamed tool progress, saved one item, and reused it on retry. The packaged desktop application and broader live failure scenarios remain unverified.

The retry flow was subsequently adjusted so a request that failed before any action was recorded can be attempted again. A durable action checkpoint prevents an older attempt from starting an action after a replacement has taken ownership. Tests cover the pre-action provider failure and competing attempts; this does not explain the earlier NIM HTTP 500.

After that change, a fresh isolated live agent-chat check with each of the same Groq and NIM models again saved one synthetic item and reused it on retry.

Phase 3 work has continued across chat, Today and capture. The item tool now handles multiple explicit IDs, quoted saved titles, common negations and bounded duplicate requests more conservatively. Partial item successes are reported with their IDs, and ordinary tool-less chat refuses recognizable actions it cannot perform. Text capture, redelivered channel capture messages and older browser-only item recovery gained retry protection; Today also warns when a lost response leaves the outcome uncertain. These checks cover specific paths and wording, not all possible actions, and the remaining gaps are tracked in [AGENT_ROADMAP.md](AGENT_ROADMAP.md).

Duplicate authorization is also limited to the requested item category and one identical-item group in a request. This avoids treating a request for two identical tasks as permission for the model to duplicate projects or multiple unrelated groups. More complex duplicate requests may need separate messages.

Recognizable counted item-creation requests now compare a completion claim with the number of distinct matching item IDs the store reported. This improves partial-completion reporting for that narrow case; more general multi-step intent and verification still need work.

### 14 December 2026 — from reliable actions to useful recall

Phase III closed for the chat and personal-item prototype after automated API checks, limited live cloud scenarios and user-reported web testing. Desktop release validation and visible progress still need follow-up.

Two experiences shaped the next plan. Friday saved a task from a title alone, raising the question of when to ask for a deadline. A longer website research request timed out after some calls succeeded, showing why Friday should preserve useful findings and resume unfinished work.

Daily use also raises a longer-term question. How can Friday remember a useful detail from last year without searching every conversation for each reply? We considered a growing tree of categories. A hackathon conversation can connect a person, a project and a commitment, so we will use categories as search hints, link related records and organize summaries by time.

The [context and memory plan](CONTEXT_AND_MEMORY.md) pairs Phase IV’s conversation context and recovery with Phase V’s searchable personal history. The design keeps local data independent of the cloud provider and gives the user control over what Friday remembers and shares.

### Phase IV — keeping a request on track

We kept quick capture simple. Friday can save “Test Alpha” and then offer a deadline or notes. When the choice matters, such as which of two tasks to change, Friday can ask first. The native agent now keeps references to the goal, corrections and open questions as older messages are shortened. It checks common changes against the local item store before reporting success.

The website timeout became a recovery test. We interrupted a request after a mix of successful and failed calls, restarted the backend and retried with another model. The retry reused eligible results and avoided a duplicate task. We also tested the reverse order. If a save depends on reading two links, a failed page stops the save until it can be checked. Uncertain external actions still need reconciliation.

Live verification exposed another failure. NVIDIA returned a bad-request status for a degraded deployment. Friday now recognizes that specific response and can try the next configured model. We verified the switch from Nemotron Ultra to Super on the live service. The shipped configuration now starts with Super. We removed the unavailable Muse Glimmer deployment and left slower models out of automatic selection after repeated timeouts. The source of the earlier website timeout is still unknown.

This completes the [Phase IV prototype milestone](AGENT_ROADMAP.md) for native agent chat. The next challenge is retrieving older personal information with clear sources and controls for correction and deletion.

### Phase V — remembering across conversations

We started with a college and internship workload in mind. A project decision might matter months later, even after hundreds of unrelated updates. We kept the history in SQLite and gave each entry a source, scope and ID. Friday can now combine text search, optional semantic matches and links between people and projects. Users decide which records can enter cloud chat.

The first long-history experiment exposed a retrieval problem. A question about cycling sometimes missed the record about a bicycle. Too many unrelated entries shared the same vector buckets, and text matches could fill every candidate slot. We added stronger ways to locate similar vectors and reserved space for semantic matches. The [offline evaluation](CONTEXT_AND_MEMORY.md#phase-v-offline-evaluation) now finds that record at all three history sizes with a simulated provider.

We also made “Remember that…” report what the database actually saved. The [Phase V prototype](AGENT_ROADMAP.md) is complete for native chat. Live memory-provider testing and broader everyday examples remain open.

### Phase VI — one request across chat and Today

The web tests left us with a practical question. If a task is saved quickly and the next step fails, how can someone tell what Friday finished? We kept a summary with each reply and gave common actions readable names. A quick save can now be checked after the fact. A failed brief can be retried without saving another copy of the task when the original request ID is preserved.

We also found two ways a growing history can mislead the assistant. Completed tasks could push current deadlines out of a report, and a retried brief could look like a new habit. We changed the database queries and how requests are counted. Another regression surfaced when a retry used a different item tool. The new setup description had changed the request comparison. We separated that description from the caller's instructions and memory evidence.

The [Phase VI prototype](AGENT_ROADMAP.md) connects the existing daily workflows. It leaves sending reminders and approving proposed routines under separate controls. The next question for Phase VII is when Friday should offer help, especially after someone has dismissed a suggestion.

### Phase VII — deciding when to offer help

The first repetition tracker counted events over the entire history. It could suggest a daily review after three unrelated saves months apart. We narrowed the evidence to 30 days. Three saves on separate Mondays can now lead to a Monday proposal. Three saves on one day give no evidence of a weekly pattern. The user chooses whether and when the reminder runs.

We used the same principle for current work. A large overdue backlog could fill every suggestion slot. Friday now reserves space for different kinds of work, shows why it selected each one and links back to the source. The empty chat screen receives only a count. A user can hide that notice, snooze an individual suggestion, pause learning or stop an approved routine.

A scheduled job finishing also tells us little about whether a message arrived. Our [restart test](tests/server/test_phase7_workflow.py) exercises a web success and an uncertain Telegram result. Friday keeps both outcomes visible and avoids a duplicate send. The [Phase VII prototype](AGENT_ROADMAP.md) is complete.

### Phase VIII — keeping Friday responsible for the answer

A long website request had already shown us what could go wrong. Some page reads succeeded, another failed, and the request timed out before Friday could summarize the findings. We wanted a useful answer even if the last step failed.

We started with a weekly review. A workload specialist checks active items, a portfolio specialist reviews completed milestones, and a planner proposes a limited number of sessions. Friday verifies the records and dates before presenting the result. For linked opportunities, a fourth specialist checks page excerpts. A model can choose an excerpt by number. It cannot turn that choice into a new action or invent a quote.

The [restart test](tests/server/test_phase8_recovery.py) illustrates why different sources need different treatment. Friday reused a successful page after checking access again, retried the failed page and refreshed Today. A task completed between attempts disappeared from the suggested workload. A [separate test](tests/server/test_phase8_deadlines.py) held the model call open and still got the excerpts back.

All eight [roadmap phases](AGENT_ROADMAP.md) now have prototype implementations. We kept delegation read-only and limited to recognizable requests. The next useful evidence will come from trying real study and internship weeks with live providers and the installed app, especially when a site fails or a free model is slow.
