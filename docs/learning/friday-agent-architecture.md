# Building Friday from OpenJarvis

A learning guide to the eight-phase assistant project, from the first prototype review to the two fixes before the personal pilot.

**The most useful bug in this story** involved two perfectly valid tasks. Friday could read both deadlines and propose a plan. Then the user said they had time for just one work session. Friday still proposed two. Following that mistake through the system explains why we needed separate ways to understand a request, retrieve context, enforce limits and verify the answer.

**Which version does this cover?** The last push in this conversation put [`2b1e27e9`](https://github.com/riteshkrkarn/friday/commit/2b1e27e94902b7efb2f6a61713274abdb8bde53b) on `main`. Links to code and tests below open that snapshot. The repository has evolved since then. The examples use the historical `src/openjarvis/` package. In a newer checkout, start with [the current chat route](../../src/friday/server/routes.py) and [specialist router](../../src/friday/agents/specialists/routing.py). Use the [current README](../../README.md) for setup.

## Reading paths

- **Product decisions** — [Starting point](#starting-point), [what the pilot was meant to answer](#the-personal-pilot).
- **Engineering** — [One request from end to end](#one-request-from-end-to-end), [the eight phases](#the-eight-phases), [two failures reproduced](#two-failures-reproduced).
- **Hands-on study** — [Test evidence](#test-evidence), [Git lab](#git-lab), [further reading](#further-reading).

## Starting point

Imagine balancing a degree, an internship and a hackathon. A good assistant should remember a project, know when the report is due, notice that the demo belongs in a portfolio and help decide what can realistically fit tonight. That everyday problem shaped the project.

OpenJarvis supplied agent runtimes, model engines, tools, storage primitives and a desktop application. The early “Second Me” plan added personal items, capture, reminders, a morning brief and routine suggestions. The product became **Friday**. Finance and automated résumé export stayed outside the first prototype. Parts of the original longer-term planning idea returned as read-only proposals in Phase VIII.

### Three decisions that shaped the build

| Decision | Reason | Consequence |
| --- | --- | --- |
| Cloud-first inference | The target laptop could not run a capable local language model. | NVIDIA NIM and Groq could handle inference. Quotas, latency and provider failures became design constraints. The checked-in model order has changed over time. |
| Keep personal records locally | The owner wanted their history to survive a change of provider. | The application owned the databases and decided what evidence a request could use. Ordinary cloud chat could still transmit messages and selected evidence. |
| Test and commit focused changes | The owner wanted a way back if a fix broke something else. | A failing case, a small change, a passing check and a named commit became the basic unit of work. We could complete a phase continuously and still preserve review points. |

### First repair pass

The first review found services that existed in the repository but did not reliably participate in the running application. We checked each workflow from the user's entry point to its observable result.

| Symptom or risk | What changed | Example commit |
| --- | --- | --- |
| Chat and Today could disagree after an edit. | Synced items with the server, enabled the item tool in the sample setup, refreshed other-channel changes and validated due dates. | [`f50f7c93`](https://github.com/riteshkrkarn/friday/commit/f50f7c9335660642be042279348b802405869f18) |
| A reminder service could exist without running. | Attached checks to server startup and shutdown, used channel adapters, recovered interrupted checks and exposed notifications in Today. | [`31d5d0b8`](https://github.com/riteshkrkarn/friday/commit/31d5d0b8c04ce08b6c3f9883390fb5443b710915) |
| A capture shortcut could stop short of a saved item. | Wired text capture to the configured model, the Windows listener to startup and Telegram capture to its connected channel. Added cloud-only Deepgram speech as an option. | [`670b88a8`](https://github.com/riteshkrkarn/friday/commit/670b88a8338a300a4d6bb1519a7da37118348d06) |
| Briefs and repetition rules were hard to use. | Displayed the brief, exposed its section preferences and connected saved items and brief requests to routine proposals. | [`5e2a5319`](https://github.com/riteshkrkarn/friday/commit/5e2a531943682ecf3fb4c4c72f54d1fac9366848) |
| A model could answer text but lose tool calls. | Repaired Groq discovery and tool-call handling, configured fallbacks and aligned the desktop API port. | [`45c623cf`](https://github.com/riteshkrkarn/friday/commit/45c623cf4c48aa76aeabc9c8afc38b4a24a34a37) |

The interface also evolved. We worked on Chat, Today, Settings, the model picker, sidebar and tool details. [The companion UI notes](chat-ui-fixes.md) explain the layout fixes with their own commits.

### Naming, attribution and Git history

We changed the user-facing identity, icons and desktop setup to Friday. Some historical package names and storage paths remained for compatibility. That explains why an older error could still mention `openjarvis-chat`.

The independent [Friday repository](https://github.com/riteshkrkarn/friday) starts with [`ac5ed7e6`](https://github.com/riteshkrkarn/friday/commit/ac5ed7e6c9e1639802e85bd537a9e724578ad0d6), a snapshot of [OpenJarvis at c05ebe99](https://github.com/open-jarvis/OpenJarvis/commit/c05ebe99e524a269a08d017ce3730a436ab4c46b). Friday's commits follow that import. This preserved the foundation and the project's own sequence of changes without importing the full upstream commit ancestry. We reviewed branches and used `main` as the working and publishing branch.

We retained the [license](../../LICENSE), [attribution notice](../../NOTICE) and [inventory of upstream modifications](../licensing/README.md). The inventory records preparation for migration. A release still needs review of the files, assets and dependencies it actually distributes. The preserved import identifies where the code came from even after the repository name changed.

## One request from end to end

Consider two consecutive messages.

> Create a task called Submit the internship report.
>
> Make that due tomorrow.

```text
Web or desktop chat
  -> POST /v1/chat/completions
  -> request settings, supplied history and available capabilities
  -> native agent chooses a direct workflow, a specialist or a model/tool loop
  -> tool executor checks access and runs the operation
  -> item store returns an ID, saved values or a failure
  -> Friday verifies the outcome and reports progress and results
  -> Today reads the same local records
```

The first turn can save a clear title and leave the date empty. The second has to identify the same item and resolve “tomorrow” in the right time zone. If two records fit, a clarification is useful. If the item was saved but the reply was interrupted, the recovery path has to find the prior result before attempting another write.

**Try tracing the boundaries.** Read [the chat endpoint](https://github.com/riteshkrkarn/friday/blob/2b1e27e94902b7efb2f6a61713274abdb8bde53b/src/openjarvis/server/routes.py), [the native agent](https://github.com/riteshkrkarn/friday/blob/2b1e27e94902b7efb2f6a61713274abdb8bde53b/src/openjarvis/agents/native_openhands.py), [the tool executor](https://github.com/riteshkrkarn/friday/blob/2b1e27e94902b7efb2f6a61713274abdb8bde53b/src/openjarvis/tools/_stubs.py) and [the SQLite item store](https://github.com/riteshkrkarn/friday/blob/2b1e27e94902b7efb2f6a61713274abdb8bde53b/src/openjarvis/tools/item_store.py), in that order. At each step ask which input authorizes the operation and what evidence comes back.

## The eight phases

### I. Cloud reliability

A streaming error from NIM could obscure its original HTTP status. The fallback logic then lost information needed to decide whether to try another provider. We preserved the error and tested the distinction between a provider problem, a rate limit and an invalid request. Once an answer has started streaming, silently replaying it through another model can duplicate or contradict text already on screen.

**Study** [`ea2d0ee5`](https://github.com/riteshkrkarn/friday/commit/ea2d0ee5b9af70be781c27c77d906b7133a95777) and [the NIM tests](https://github.com/riteshkrkarn/friday/blob/2b1e27e94902b7efb2f6a61713274abdb8bde53b/tests/engine/test_nim.py). A provider fallback helps when one endpoint is unavailable. Recovering a multi-step task after a failure requires additional state, which came in Phase IV.

### II. Identity and capabilities

The original “What can you do?” answer was generic because the active native chat path received a generic prompt. Other code already knew about Friday's features. We connected the active path to Friday's identity, time context, tool list and service status.

A useful answer separates **available in this chat**, **available elsewhere in Friday** and **needs setup**. For example, seeing a reminder preview is different from having a running scheduler and an authorized delivery channel. The same distinction is exposed by `GET /v1/capabilities`.

**Study** [`0ece8361`](https://github.com/riteshkrkarn/friday/commit/0ece83610e529ca827bbd791bb9a935006008903) and [the capability snapshot](https://github.com/riteshkrkarn/friday/blob/2b1e27e94902b7efb2f6a61713274abdb8bde53b/src/openjarvis/server/capabilities.py). Compare a normal session with a tools-disabled session. The answer should change with the actual configuration.

### III. Reliable and truthful actions

We treated the database as the evidence for a save. A model can propose an operation, but its wording cannot prove the action happened. We checked explicit IDs, ambiguous names, negative instructions, multiple creations and partial results. We separated “task saved” from “reminder scheduled”.

| Situation | Expected behavior |
| --- | --- |
| “Create Test Alpha” | Save a clear title, avoid inventing a deadline and offer to add details. |
| Two items called Lab, then “Mark Lab done” | Ask which one. Neither should change yet. |
| Save succeeded but the connection dropped | Look for the verified receipt when the original request is retried. Avoid a duplicate. |
| A tool may have run before cancellation | Report uncertainty. Check the destination before repeating an action that may already have happened. |

**Idempotency** means that a protected retry has the same effect as one successful operation. Repeating the same sentence as a brand-new request may represent a second intentional task. The client therefore keeps the operation identity separately from the wording.

Your Windows launch failed because PowerShell could not find `cargo`, which Tauri uses to inspect its Rust workspace. The web frontend could still exercise the same backend. You verified chat, item creation and retrieval, multiple tasks, negation, persistence, filters, status changes, portfolio updates and removal. You did not see live tool progress. That observation helped motivate the persistent summary in Phase VI.

Your feedback also changed our test strategy. We moved repetitive checks into [isolated API scenarios](https://github.com/riteshkrkarn/friday/blob/2b1e27e94902b7efb2f6a61713274abdb8bde53b/tests/server/test_phase3_api_workflow.py) and kept [live provider behavior](https://github.com/riteshkrkarn/friday/blob/2b1e27e94902b7efb2f6a61713274abdb8bde53b/tests/server/test_phase3_live_cloud.py) as a separate opt-in suite. That left human testing time for judgment, natural wording and confusing interactions.

### IV. Context and multi-step reasoning

You reported a long website request that made several tool calls, encountered a failure and eventually timed out. A free provider could have contributed, but we never established the exact cause. We designed recovery around what Friday could prove had already happened.

The agent tracked the objective, selected item IDs, corrections, open questions and constraints. When prompts became too large, it shortened older tool output first and could retrieve bounded excerpts of the original history. If user instructions had to be shortened, the agent blocked writes to avoid losing a restriction.

**Worked example — two websites and a dependent task**

1. A user asks Friday to compare two opportunities and create a task only after checking both.
2. Page A succeeds. Page B times out. Friday can show A's verified excerpt, explain what is missing and hold the task.
3. The user chooses **Retry request**. The client resubmits the original messages, conversation ID and request ID. The server checks that the request still matches and that access is still allowed.
4. Friday can reuse eligible evidence for A, fetch B and check whether the dependent action is now justified. An uncertain external write must be reconciled before repeating it.

The historical client and server retained eligible recovery evidence for up to 24 hours. A checkpoint stored bounded results and operation states. It excluded hidden reasoning. This was explicit recovery, with no promise of automatic continuation after the laptop shut down. The historical configuration allowed 300 seconds for an agent request, and individual calls could have shorter deadlines.

**Study** [working context](https://github.com/riteshkrkarn/friday/blob/2b1e27e94902b7efb2f6a61713274abdb8bde53b/src/openjarvis/agents/working_context.py), [client retry state](https://github.com/riteshkrkarn/friday/blob/2b1e27e94902b7efb2f6a61713274abdb8bde53b/frontend/src/lib/chat-retry.ts) and [the API workflow tests](https://github.com/riteshkrkarn/friday/blob/2b1e27e94902b7efb2f6a61713274abdb8bde53b/tests/server/test_phase4_workflow.py). Try explaining why changing a request ID can change the outcome even when the visible message stays the same.

### V. Personal memory

You asked what would happen after six months or a year of daily conversations. A category tree can help people browse, but a single decision might belong to a person, an internship, an event and a date. A rigid tree forces one path or repeated copies. We kept the record once and gave the system several ways to find it.

The research discussion drew on time-based lifelogs, wearable assistants, knowledge graphs and long-term memory benchmarks. The [design notes](https://github.com/riteshkrkarn/friday/blob/2b1e27e94902b7efb2f6a61713274abdb8bde53b/CONTEXT_AND_MEMORY.md) preserve the references, including Omi, Limitless, Graphiti and LongMemEval. We used the ideas to design a bounded local retrieval path.

| Memory type | Example | How it helps |
| --- | --- | --- |
| Working | “Make the second one due Friday.” | Resolve a reference within the supplied conversation. |
| Short-term | A page already read before a timeout | Resume eligible unfinished work. |
| Episodic | “We submitted the demo on Tuesday.” | Reconstruct an event with a source and date. |
| Semantic | “My internship mentor is Mira.” | Find a fact and distinguish its current and previous versions. |
| Procedural | “Ask me before creating a recurring reminder.” | Represent a preferred way of working alongside approval rules. |
| Profile | Cloud-first setup and stable preferences | Reuse a small set of relevant details. |

These are ways of using information. Several can share the same database. The item store remains authoritative for mutable task status.

**The nine implementation steps**

1. Give memories stable IDs, sources and an owner, project and conversation scope. Import eligible legacy records.
2. Capture eligible statements with consent. Keep automatic suggestions pending review.
3. Index text with SQLite FTS5. Add optional semantic search for eligible shared records.
4. Link entities by ID and inspect a bounded set of direct relationships.
5. Preserve earlier versions when a fact changes. Distinguish when something happened from when it was learned.
6. Build dated summaries and invalidate affected summaries when records change.
7. Rank relevant evidence within a prompt budget. A search may return no evidence.
8. Put review, sharing, correction, exclusion and forgetting controls in Settings and the API.
9. Evaluate retrieval across different history sizes, corrections, ambiguity, missing information and simulated provider failure.

**A correction exercise.** Save a synthetic preference privately. Check local search. If you want to test cloud recall, enable the relevant controls and share that record. Correct it and ask again in a fresh chat. The correction starts private. Re-share it deliberately to use the new version. A fresh chat matters because an earlier message can still contain the old text. Deleting a memory cannot remove copies already sent to a provider.

**How retrieval scaled in the recorded experiment**

| Simulated history | Routine events | Median ranked lookup | 95th percentile |
| --- | ---: | ---: | ---: |
| 14 days | 168 | 18.70 ms | 27.64 ms |
| 182 days | 2,184 | 30.49 ms | 41.71 ms |
| 365 days | 4,380 | 31.69 ms | 54.46 ms |

For six answerable questions, the expected record appeared among the first five results six times with ranking and four times with basic text search at each size. All 15 missing-evidence trials abstained correctly. The evaluation used fixed questions and simulated embeddings. These measurements cover retrieval. Real model latency, cost and answer quality require separate measurements.

**How much space will daily use take?** Record counts and lookup times cannot answer that question. Measure the data directory before and after a representative week. For example, 10 MB of growth over seven days would project to roughly 521 MB per year at a constant rate. Friday's actual footprint was not measured here. Count indexes, traces, attachments and browser data separately. Short-lived checkpoints can flatten out as older entries expire.

**Study** [search](https://github.com/riteshkrkarn/friday/blob/2b1e27e94902b7efb2f6a61713274abdb8bde53b/src/openjarvis/memory/search.py), [ranking and consent](https://github.com/riteshkrkarn/friday/blob/2b1e27e94902b7efb2f6a61713274abdb8bde53b/src/openjarvis/memory/recall.py), [corrections](https://github.com/riteshkrkarn/friday/blob/2b1e27e94902b7efb2f6a61713274abdb8bde53b/src/openjarvis/memory/timeline.py) and [the evaluation cases](https://github.com/riteshkrkarn/friday/blob/2b1e27e94902b7efb2f6a61713274abdb8bde53b/tests/memory/test_personal_evaluation.py).

### VI. Connecting daily workflows

We unified existing features across 18 focused changes. The important test was whether a single request could cross several components without losing the user's intent.

> Capture task: Submit internship review tomorrow, then show my morning brief and preview reminders.

The capture must commit before the brief is built. The brief should reflect current records and saved preferences. A reminder preview should send nothing. If one section fails, the user should still see which earlier steps succeeded.

- **One source of truth.** Chat, Today, capture, reports and reminders used the same application-specific item database. Today refreshed on conflicting edits. Version checks guarded against a stale screen reversing a newer change.
- **Visible progress.** The server emitted operation names and outcomes while work ran. The web client preserved a summary after reload. A fast operation could still finish before someone noticed its live event.
- **Safer retries.** A retry could reconcile reordered saves. A recording with a stable identity could be recognized before another transcription. A newly recorded voice message has a different identity.
- **Delivery evidence.** A channel could confirm delivery, fail or leave the outcome uncertain. A completed job alone could not prove a person received a message.

**Study** [shared stores](https://github.com/riteshkrkarn/friday/blob/2b1e27e94902b7efb2f6a61713274abdb8bde53b/tests/server/test_phase6_stores.py), [progress events](https://github.com/riteshkrkarn/friday/blob/2b1e27e94902b7efb2f6a61713274abdb8bde53b/tests/server/test_phase6_progress.py) and [the rendered transcript](https://github.com/riteshkrkarn/friday/blob/2b1e27e94902b7efb2f6a61713274abdb8bde53b/frontend/src/components/Chat/ToolProgress.test.tsx).

### VII. Proactive assistance and learning

Seventeen changes put user control around recurring assistance. Three recent qualifying actions could support a proposal. A weekly proposal required evidence on three distinct dates with the same weekday. The user could edit, approve, reject, pause or stop a routine.

Friday limited the list to three suggestions and made room for different categories, so a large overdue backlog would not crowd out a portfolio update. Dismissing a suggestion left the underlying item intact. An empty chat could show a count without exposing private titles.

**Worked example — partial delivery.** The restart test simulated successful web delivery and an uncertain Telegram result. Friday retained both states, avoided a duplicate send and respected a later stop. The scheduler used the server's local clock and needed the server running. Missed days were not replayed. A send already in flight could still finish.

**Study** [the approval, restart and revocation test](https://github.com/riteshkrkarn/friday/blob/2b1e27e94902b7efb2f6a61713274abdb8bde53b/tests/server/test_phase7_workflow.py). Track three distinct events as you read it — a proposal, permission to run and evidence of delivery.

### VIII. Specialist delegation

Friday remained responsible for choosing the work, checking the results and explaining gaps. The four specialists ran in sequence. A weekly review could run locally without another model call. Each specialist received only the reads assigned to it.

| Specialist | Input and output | Guardrail |
| --- | --- | --- |
| Workload | Open and in-progress items, prioritized by due date and state | Up to 24 items per status, with truncation reported. |
| Portfolio | Completed milestones needing attention, or completed projects for a résumé question | No portfolio edits or invented accomplishments. |
| Research | Excerpts from up to three supplied public links | An optional model could select passage numbers. Friday reconstructed the quotes from the pages. |
| Planner | Verified records and a budget of up to seven sessions | Proposed dates were checked against the horizon, deadlines and, after the pilot fixes, availability. No calendar writes. |

The research specialist screened passages for potential sensitive data, kept tools and Today records out of the selector and rejected invalid indexes or model-suggested tool calls. A failed selector could fall back to direct excerpts. Missing required pages could block a dependent plan while independent results remained visible. Conflicting dates required confirmation.

The original long-request problem also influenced timing. We capped optional passage selection at 15 seconds and reserved the smaller of two seconds and 20% of the request deadline for reporting. A burst of weekly reviews exposed a separate local tool rate limit. Friday learned to display the retry delay while retaining completed work.

**Study** [coordination](https://github.com/riteshkrkarn/friday/blob/2b1e27e94902b7efb2f6a61713274abdb8bde53b/src/openjarvis/agents/specialists/coordinator.py), [assigned reads](https://github.com/riteshkrkarn/friday/blob/2b1e27e94902b7efb2f6a61713274abdb8bde53b/src/openjarvis/agents/specialists/sources.py), [independent verification](https://github.com/riteshkrkarn/friday/blob/2b1e27e94902b7efb2f6a61713274abdb8bde53b/src/openjarvis/agents/specialists/verification.py) and [recovery after restart](https://github.com/riteshkrkarn/friday/blob/2b1e27e94902b7efb2f6a61713274abdb8bde53b/tests/server/test_phase8_recovery.py).

### The Windows memory race we found along the way

A broader test once preserved 106 of 120 temporary facts. The failure was intermittent. A separate stress check made the underlying Windows file interactions observable. This affected the legacy JSONL fact store, which is separate from the personal SQLite database.

| Problem | Repair |
| --- | --- |
| A reader could briefly deny atomic replacement. | [`c2b93fa6`](https://github.com/riteshkrkarn/friday/commit/c2b93fa60eb6191fa8337e6214bc9171bfabe93a) kept the complete temporary file and retried replacement for a bounded period. |
| Two writers could race while initializing the lock file. | [`c697fd69`](https://github.com/riteshkrkarn/friday/commit/c697fd696d06d731caa82db996a7c7f12c2c92f0) locked the byte range without first writing an unprotected sentinel. |
| A denied read could look like an empty store. | [`78203316`](https://github.com/riteshkrkarn/friday/commit/78203316a00348845f40149e9111d8b153dd4435) coordinated readers and propagated persistent errors so a failed read could not justify overwriting existing data. |

Fifteen rounds with eight writers preserved 1,800 facts. A separate check exercised four readers during 41 writes. The [current fact-store tests](../../tests/memory/test_fact_store.py) show how to reproduce transient and persistent errors. **The lesson** is to distinguish “there are no records” from “I could not read the records”.

## Two failures reproduced

After Phase VIII, we tested whether the assistant could handle ordinary language from a student balancing college and an internship. We used the real chat API and SQLite store with disposable records and a scripted model. This let us observe routing and saved state independently of a provider's answer quality.

### 1. Everyday wording missed the specialist

| Known command | Natural version from the review | Expected workflow |
| --- | --- | --- |
| Plan my day | What should I work on today after class? | Workload and planner |
| Plan my week in 3 sessions | I have three free evenings this week. Can you fit my internship and college work around those? | Workload and planner, preserving the evening window |
| Prepare my weekly review | Can you go over my week and tell me what I missed? | Workload, portfolio and planner |
| Review my portfolio | Which of my finished projects should I put on my resume? | Portfolio, restricted to completed projects |

Before the fix, all four commands went to specialists and all four conversational variations went to the general model. This established a routing gap. It could not tell us whether a particular live model would have answered well.

**Fix** [`48caef1b`](https://github.com/riteshkrkarn/friday/commit/48caef1bae929246080da65e4104e0cdf377aee8) normalized supported questions, polite openings, number words and time windows. A résumé question could include a finished project already marked as updated. A routine portfolio review continued to show pending updates. Mixed commands, quoted instructions and unrelated questions stayed outside this read-only path.

Afterwards all eight examples reached the intended specialists without calling the model. The tests covered regular and streaming responses. Read [the language rules](https://github.com/riteshkrkarn/friday/blob/2b1e27e94902b7efb2f6a61713274abdb8bde53b/src/openjarvis/agents/specialists/language.py) next to [the positive and negative examples](https://github.com/riteshkrkarn/friday/blob/2b1e27e94902b7efb2f6a61713274abdb8bde53b/tests/server/test_phase8_conversation.py). These were bounded English patterns. More natural phrasing still needed field testing.

### 2. The planner ignored the user's available time

We created two tasks due today, **Practice for viva** and **Internship report**. Each test supplied a different prior message, then asked “Plan my day”.

| Earlier message | Before | After |
| --- | --- | --- |
| I can only do one work session today. I have a class and an internship shift. | Two sessions | One session, with the second item still visible |
| I have already decided. Do not schedule any work today. I am ill. | Two sessions | No sessions, both tasks still stored |
| I only have two hours tonight. | No reliable conversion from hours to sessions | Ask how many sessions to use |

**Root cause.** The specialist path used a default capacity, and the normal memory lookup was skipped. The planner received the tasks but lacked the user's limit. Neither of the first two failures required a cloud call, so changing providers could not repair them.

**Fix** [`2b1e27e9`](https://github.com/riteshkrkarn/friday/commit/2b1e27e94902b7efb2f6a61713274abdb8bde53b) connected three operations.

1. **Extract limits.** Inspect the current request and up to eight prior user turns. Ignore assistant or tool text as a source of availability. Handle explicit limits, days off, preferred windows and corrections.
2. **Check personal context.** Use eligible, confirmed, shared facts or preferences in the current scope when recall and cloud processing are enabled. Extract typed limits locally. Recheck consent, ignore stale relative dates in saved records and ask when saved limits conflict. A newer explicit statement can override a saved preference for the same period.
3. **Enforce and verify.** Allocate sessions within daily capacity. If today is blocked and a task is due today, report the conflict. Moving it to tomorrow would hide the missed deadline. Verify the result independently before rendering it.

The planner continued to give advice. It could not check an actual class timetable. Earlier chat messages at this snapshot had no individual dates, so a relative phrase such as “today” in an old conversation needed a fresh statement or a new chat on a later day.

**Study** [the limit parser](https://github.com/riteshkrkarn/friday/blob/2b1e27e94902b7efb2f6a61713274abdb8bde53b/src/openjarvis/agents/specialists/availability.py), [the planner](https://github.com/riteshkrkarn/friday/blob/2b1e27e94902b7efb2f6a61713274abdb8bde53b/src/openjarvis/agents/specialists/planning.py) and [the API regression tests](https://github.com/riteshkrkarn/friday/blob/2b1e27e94902b7efb2f6a61713274abdb8bde53b/tests/server/test_phase8_availability.py). Look for the test where the user corrects a memory. The revised version deliberately requires sharing again.

## Test evidence

These numbers describe different runs with overlapping coverage. Adding them together would double-count tests.

| Checkpoint | Recorded evidence |
| --- | --- |
| Initial architecture review and Phase I | The review found ten NIM streaming failures among 365 checks. The later targeted baseline passed 377 mocked-provider checks. |
| III | 124 API and regression checks passed. Three separate live Groq scenarios used synthetic data. The owner exercised the web app. |
| IV | 656 backend and 163 frontend checks passed. Limited live Groq and NVIDIA checks included fallback and multi-turn actions. |
| V | 799 selected backend and 166 frontend checks passed, plus the synthetic memory evaluation. |
| VI | 860 backend and 171 frontend checks passed. The browser tests used a controlled stream. |
| VII | 882 backend and 177 frontend checks passed. A separate 23-test run covered the new proactive workflows. |
| VIII | 968 backend and 177 frontend tests passed. Fourteen native Rust rate-limiter cases were skipped. TypeScript checking and the production web build passed. |
| Review and pilot fixes | 49 checks were rerun in the review. The routing fix passed 107 checks. The subsequent broader run passed 1,000 and the final focused run passed 157. We also checked 2,500 generated weekly workloads against capacity and deadlines. |

A unit test can show that a rule works. An API test can show that the rule was reached and the right record changed. A live provider check can reveal differences in tool calling. Only daily use can tell us whether Friday reliably saves time. The conversation ended before the 14-day pilot produced results.

## The personal pilot

The recommendation was a **14-day web-first pilot** with two ordinary requests and one challenge each day. Keep the existing calendar as a backup, use disposable records for destructive tests and use public pages for research. Test real delivery only to a destination you control.

| Days | Focus | Daily challenges in order |
| --- | --- | --- |
| 1–3 | Basic trust | Check capability claims against Settings, capture and revise a task, disambiguate two tasks called Lab. |
| 4–7 | Judgment | Test negation and correction, a one-session limit, natural wording versus a known command, and Stop followed by a protected retry. |
| 8–11 | Memory and research | Check that a private fact stays private, correct a shared fact across a restart, compare public sources, and handle a missing page. |
| 12–14 | Proactivity | Snooze a suggestion, compare reminder activity with actual receipt, and assess a weekly review against real availability. |

For each ordinary request, write down the intended outcome before asking. Score the first attempt before helping Friday. A necessary clarification can still count as a pass. A rescue prompt counts as assisted. Keep untested cases separate.

```text
Day and workflow |
Sanitized request |
Expected result and source of truth |
What actually happened |
Pass / Assisted / Fail / Untested |
Model if known | First visible activity | Total time | Retries |
Net minutes saved after checking and corrections |
Trust incident or follow-up test |
```

The proposed target was **at least 24 of 28 ordinary requests without a rescue prompt**, with positive net time saved in week two. Score the 14 challenges separately. A wrong-target write, duplicate, false confirmation, unauthorized disclosure or unintended send should pause that workflow until the failure has a regression test.

The remaining work at this checkpoint included live provider variation, real websites, long-term memory quality, voice input, actual reminder delivery, laptop sleep and restart, and the packaged desktop build. A future ability to resume “yesterday's research” automatically and genuine calendar-aware scheduling were ideas for later work.

## Git lab

The final checkpoint has 318 commits in its history, including the imported foundation and development that predates this conversation. For a complete file-by-file account, use the history below. These commands inspect snapshots without switching branches or changing your working files.

```powershell
# Read the historical sequence and see which files changed.
git log --reverse --oneline --stat 2b1e27e9

# Compare the milestone with the two fixes made before the pilot.
git diff --stat 556da02b 2b1e27e9
git show 48caef1b -- tests/server/test_phase8_conversation.py
git show 2b1e27e9 -- tests/server/test_phase8_availability.py

# Read the planner as it existed at that point, even after a package rename.
git show 2b1e27e9:src/openjarvis/agents/specialists/planning.py
```

| Jump to a checkpoint | Commit |
| --- | --- |
| Foundation import and user-facing Friday branding | [`ac5ed7e6`](https://github.com/riteshkrkarn/friday/commit/ac5ed7e6c9e1639802e85bd537a9e724578ad0d6) · [`2ec5b7c6`](https://github.com/riteshkrkarn/friday/commit/2ec5b7c6a15802ffa281ea190cf61dd0c13e8557) |
| Cloud reliability and capability awareness | [`ea2d0ee5`](https://github.com/riteshkrkarn/friday/commit/ea2d0ee5b9af70be781c27c77d906b7133a95777) · [`b8464122`](https://github.com/riteshkrkarn/friday/commit/b8464122e2188ee37148e5dbf2c8fd5df7fd0da9) |
| Action reliability and context milestones | [`d1de67d1`](https://github.com/riteshkrkarn/friday/commit/d1de67d123dee3f0b6d2b96252a2e7db603afd6e) · [`babbb897`](https://github.com/riteshkrkarn/friday/commit/babbb897a69cc21ca2bd069849762f1a866e7756) |
| Memory and connected workflows | [`2d1056c5`](https://github.com/riteshkrkarn/friday/commit/2d1056c53a70802677ae56204c0832559884062a) · [`1a1b59a4`](https://github.com/riteshkrkarn/friday/commit/1a1b59a46281e0f297b1a94f172d9ba3e89d73c8) |
| Proactive assistance and delegation | [`b2d647dc`](https://github.com/riteshkrkarn/friday/commit/b2d647dcde27a0638b531894bb4491ef8dec0699) · [`556da02b`](https://github.com/riteshkrkarn/friday/commit/556da02b8674c42d441469d51dd061882a17df18) |
| Conversational routing and personal planning | [`48caef1b`](https://github.com/riteshkrkarn/friday/commit/48caef1bae929246080da65e4104e0cdf377aee8) · [`2b1e27e9`](https://github.com/riteshkrkarn/friday/commit/2b1e27e94902b7efb2f6a61713274abdb8bde53b) |

We pushed completed batches to the independent repository, then checked that local and remote `main` resolved to the same commit at the end of this conversation. Graphify helped trace relationships across a large codebase. We refreshed the graph after source changes and used the actual diffs and tests to verify behavior.

**Practice exercise.** Pick the one-session case. Predict what the user will see, find the test that checks the number of actual sessions, then follow the value from routing to planning to verification. Finally ask what would go wrong if only the heading said “one session” and the list still contained two. That distinction between presentation and behavior drove much of this project.

## Further reading

| Question | Where to go |
| --- | --- |
| Why did the original product direction change? | [Original scope](https://github.com/riteshkrkarn/friday/blob/2b1e27e94902b7efb2f6a61713274abdb8bde53b/PLAN.md) and [project history](https://github.com/riteshkrkarn/friday/blob/2b1e27e94902b7efb2f6a61713274abdb8bde53b/JOURNEY.md) |
| Which individual tasks were checked off? | [Eight-phase roadmap at the checkpoint](https://github.com/riteshkrkarn/friday/blob/2b1e27e94902b7efb2f6a61713274abdb8bde53b/AGENT_ROADMAP.md) |
| How did memory ranking and the retrieval experiment work? | [Context and memory design](https://github.com/riteshkrkarn/friday/blob/2b1e27e94902b7efb2f6a61713274abdb8bde53b/CONTEXT_AND_MEMORY.md) |
| How were manual and automated tests divided? | [Historical test checklist](https://github.com/riteshkrkarn/friday/blob/2b1e27e94902b7efb2f6a61713274abdb8bde53b/test.md) and [today's manual testing guide](../../MANUAL_TESTING.md) |
| What should I run in the current checkout? | [Current README](../../README.md) and [current roadmap](../../AGENT_ROADMAP.md) |
