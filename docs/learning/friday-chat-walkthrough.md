# Building Friday from a conversation to a working product

A learning guide to Phases IX–XVII, the homepage, the rebrand and the workspace redesign. This account ends with the navigation cleanup on 23 December 2026.

**Start with a small bug.** Tell Friday “I've only got time for one session today.” Then say “Plan my day.” In the original diagnostic, Friday could recognize the second message perfectly and still suggest three sessions. The missing information was in the first message. That observation shaped the rest of the project.

This guide follows the changes from `b69a79ad` through [the last commit in this chat](https://github.com/riteshkrkarn/friday/tree/db80c5ebf57a2695c96e631fb85a12535b7e3a76). Later provider and performance work is outside this account. File links open your checkout. To see a file exactly as it was here, use `git show db80c5eb:path/to/file` from the repository root.

**For a five-minute read**, start with [the example conversation](#a-conversation-in-three-phases), [the connected workflow](#one-request-with-several-steps) and [the full provider results](#the-full-provider-results). For a hands-on session, try [the four exercises](#four-short-exercises) with the code open.

## Reading map

| If you want to understand… | Start here |
| --- | --- |
| Why the phases came in this order | [The original problem](#the-original-problem) |
| How Friday remembers a correction | [A conversation in three phases](#a-conversation-in-three-phases) |
| How it chooses tools and protects email and notes | [The tool catalog and connected accounts](#the-tool-catalog-and-connected-accounts) |
| What a pasted GitHub link can actually do | [From a repository to a usable skill](#from-a-repository-to-a-usable-skill) |
| How a plan and an email draft fit together | [One request with several steps](#one-request-with-several-steps) |
| What happened in the NIM and Groq tests | [How we measured reliability](#how-we-measured-reliability) |
| Why the site, app, sidebar and navbar changed | [Making Friday feel like one product](#making-friday-feel-like-one-product) |
| How to run it, test it or investigate a bug | [Practice in the repository](#practice-in-the-repository) |

## The original problem

Friday already had a local server, Chat, Today, saved tasks, memory, tools and specialist workflows from [the first eight phases](../../AGENT_ROADMAP.md). Our review identified a gap between what those systems could do and what a person could reliably ask for in ordinary language.

We tested ten ways of saying “one session” and ten ways of saying “no work today.” Each statement was followed by “Understood.” and then “Plan my day.” The original local router got **5 of 10 in each group**. Every miss returned three sessions. This measured one component on 20 examples, so it says little about general conversation quality. The [original examples and roadmap](../../friday-next.md) make the experiment reproducible.

The order of work mattered. We taught Friday to interpret a request, carry corrections forward and show a reviewable proposal. Then we exposed available tools, added sources and skills, connected the steps, and tested what actually happened. Otherwise, an error about which task “it” referred to could become a real edit.

### Where a message goes

```text
Chat composer in React
    ↓  message, conversation ID and relevant history
FastAPI on the local machine
    ↓  prepare the turn and resolve references
Native Chat agent
    ├─ use a known local workflow when the request is clear
    ├─ ask the configured model to interpret unresolved language
    └─ offer eligible tools when a tool is needed
          ↓  check proposed arguments, access and current availability
       Local records, selected source snapshots or a reviewed adapter
    ↓
Chat shows evidence, a plan, a clarification or an editable preview
    ↓  when the workflow requires approval
A separate approved action, followed by a recorded outcome
```

This is a map of possible paths. A rewrite can finish without a tool. A clear local request can finish without a model. A reply preview leaves the external write pending.

Follow one message through [InputArea.tsx](../../frontend/src/components/Chat/InputArea.tsx), [the server routes](../../src/friday/server/routes.py) and [the native agent](../../src/friday/agents/native_openhands.py). Today and Chat share the local item store. Browser chat history, optional personal memory and connected-source indexes have different lifetimes and permissions.

## A conversation in three phases

Imagine two tasks in Today. A lab report is due today and a portfolio update has no deadline. The following conversation uses invented records to illustrate the behavior.

| You say | What Friday should do | What to inspect |
| --- | --- | --- |
| “I've only got time for one session today.” Then “Plan my day.” | Recommend the lab report and explain why the other task was left out. | The limit came from the earlier turn. |
| “Actually, keep today free.” | Replace the limit with zero and explain the change. | Both tasks still have their original status. |
| “What about tomorrow?” | Shift the proposal to tomorrow and flag the earlier deadline. | The lab report's due date remains today. |
| “I only have 30 minutes.” | Ask how many sessions that means when the count is unclear. | Friday must not invent a session length. |
| “One.” | Resolve the outstanding question in this conversation. | The answer belongs to the pending question. |

### Phase IX — Turn natural wording into a checked request

The practical answer to “Do we have to hardcode every phrasing?” was to define the **meaning we need to extract**. Local rules still handle familiar, unambiguous cases. For an unresolved planning constraint, Friday can make one model call with tools disabled. The model proposes a small record like this one.

```json
{
  "goal": "plan",
  "mode": "suggest",
  "day": "today",
  "max_sessions": 1,
  "evidence_turn": 1,
  "evidence": "I've only got time for one session today."
}
```

The evidence fields are the important part. They let Friday check whether the cited user turn exists and contains the quoted wording. The interpreter also checks the allowed fields, the day, the suggestion mode and an integer session count from 0 through 7. Quoting a real sentence helps catch invented evidence. A model can still misunderstand a real sentence, which is why examples and follow-up tests matter.

When a detected limit remains unresolved, including invalid output or unavailable inference, Friday asks a focused question. The planner works from validated constraints and actual records. The interpreter has no authority to edit a task.

**Read the code.** In [interpretation.py](../../src/friday/agents/specialists/interpretation.py), compare `resolve` with `_check`. The first decides when interpretation is useful. The second decides which output is acceptable. Then read the [planning tests](../../tests/server/test_phase9_planning.py) for timeouts, rejected output and short answers.

### Phase X — Keep track of what the user is correcting

[WorkingContext](../../src/friday/agents/working_context.py) tracks dated turns, unresolved questions and ordered item references. [The follow-up handler](../../src/friday/agents/specialists/followups.py) prepares one interpretation of the turn that memory selection, Chat and planning can share.

- **Corrections replace constraints.** “Actually, make it one” revises an applicable limit. Combining the old and new limits would preserve a contradiction.
- **References depend on order.** “The second one” needs the earlier list. If the assistant was already waiting for a selection to complete a status change, the selected item still goes through the executor and its result checks.
- **Dates depend on when the message was written.** Yesterday's “today” should expire at the day boundary. Clients without timestamps have a real limitation here.
- **Conversation context has a scope.** Switching topics or chats can invalidate a reference. Saving a recurring private preference takes a separate confirmation.

The [context tests](../../tests/server/test_phase10_context.py) are useful examples of testing a sequence of messages as one unit.

### Phase XI — Explain a recommendation in Chat

The server builds a [verified review](../../src/friday/agents/specialists/review.py). [PlanSummary](../../frontend/src/components/Chat/PlanSummary.tsx) puts the recommendation first, followed by its deadline or status, available sessions, exclusions and changes since the previous suggestion. Task links open the corresponding item in Today. **Review details** exposes IDs and tool activity when needed.

Complete local plans and portfolio reviews use this layout. Incomplete reviews and research keep their warnings and source text visible. **Review my week**, **Suggest one fewer session** and **Discuss in Chat** prepare editable prompts. The user decides when to send them.

**A useful test** is to compare the item record before and after revising a plan. A different recommendation is expected. A changed task date would be a bug. See the [API checks](../../tests/server/test_phase11_reviews.py) and [component tests](../../frontend/src/components/Chat/PlanSummary.test.tsx).

## The tool catalog and connected accounts

### Phase XII — Let a tool describe when it is useful

A list of tool names in a prompt goes out of date as soon as a tool disconnects. We gave native Chat and [runtime discovery](../../src/friday/server/capabilities.py) a common [tool catalog](../../src/friday/tools/catalog.py). Each entry describes the tool's purpose, stable ID, accepted arguments, permissions, where data goes and whether the tool is ready.

1. Friday builds the available choices from the running agent. `GET /v1/capabilities` exposes `chat_tools` and setup issues under `unavailable_tools`.
2. The catalog orders eligible choices by relevance. The model can select one by meaning during its normal turn. This avoids a separate model call just to pick a tool.
3. Before execution, Friday checks that the operation was offered and is still bound and permitted. This matters if access changes while a response is in flight. Nested steps in skills also need permission.
4. The result is evidence. Instructions embedded in an email, page or downloaded guide cannot grant permission for another action.

For example, “Which saved projects are still underway?” calls for a filtered item lookup. “Make this paragraph shorter” can be answered directly. The [catalog tests](../../tests/server/test_phase12_catalog.py) attach an unfamiliar lookup tool and exercise revoked access, disabled tools and denied writes. This is a stronger design test than adding another phrase to a familiar tool's examples.

### Phase XIII — Ask about Gmail and Notion

Under **Data Sources → Sources**, Gmail and Notion have separate connections. [Source controls](../../frontend/src/pages/ChatSourceAccess.tsx) determine what enters [the local snapshot](../../src/friday/connectors/chat_sources.py). [Connected search](../../src/friday/tools/connected_search.py) retrieves evidence from that snapshot and rechecks access before returning it.

| Decision | Effect at this checkpoint |
| --- | --- |
| Connect Gmail for reading | Google's read grant covers the mailbox. Friday limits indexing to selected labels and up to 100 recent messages per label. |
| Connect Notion | Select shared pages or data sources. Select child pages separately when their body text matters. |
| Sync | Choose up to 20 entries per source. Snapshots older than 24 hours are flagged. Re-sync when current information matters. |
| Allow model summaries | The model can see the question. Matching excerpts stay local by default. A joint model summary requires permission for both sources and runs without tools. |
| Turn off Chat access | Remove that local Chat index while keeping the connection. Disconnect also clears local credentials. Earlier answers can remain visible in history. |

Suppose the email says **June 12** and the notes say **June 9** for the same poster. Friday should cite both, show the disagreement and leave the date open. “Only check my notes” must block mailbox access even if the model requests both sources. The [source tests](../../tests/server/test_phase13_sources.py) check the actual reads, including missing lookups and revoked access.

These grants belong to the server profile. Anyone who can use that profile's Chat can potentially use enabled operations. The setup assumes a trusted, single-user server.

## From a repository to a usable skill

### Phase XIV — Review the exact material being installed

You wanted to paste a repository link once and ask for the capability later in natural language. Two different jobs were hidden in that request. A **guide** gives Friday a method to follow. A **tool adapter** gives Friday a specific way to run an operation. They have different permissions.

The guide installer follows this sequence.

1. Paste a public GitHub repository or supported folder link in Chat or **Skills → Add from GitHub**.
2. The [resolver](../../src/friday/skills/sources/public_github.py) pins the source to a commit and reads bounded text. Friday handles `SKILL.md`, Markdown playbooks directly under `skills/`, simple `skill.toml` calculator workflows and a supported README fallback.
3. Inspect the [review screen](../../frontend/src/components/SkillReview.tsx). Check the revision, license, text, dependencies, credential names and **When should Friday use this?** That description influences future tool selection.
4. **Approve, test and enable** checks the selected document locally and adds it to native Chat. An approved guide can accompany the current question in a separate model call without tools. The answer links to the reviewed revision.
5. Disable, remove or review an update in Skills. The [local library](../../src/friday/server/repository_skills.py) retains one previous version for rollback. Review links expire after 15 minutes or a server restart.

A temporary profile exercised **17 Sellbird playbooks, one Agent Reach guide and two LearnHarness guides**. One useful example is a sales question about a prospect who wants pricing but has no budget owner. An enabled qualification guide can suggest what to ask next without reading a single lead from the actual application.

Pinning means the text you approve today stays stable if the repository changes tomorrow. The local test establishes that a guide loads or a supported calculation runs. Answer quality and external application access need separate checks. Repository scripts, package installation and arbitrary shell commands remain outside this importer.

### Phase XV — Give external operations narrow access

**Skills → Tools in Chat** offers separate **Test and enable** controls. Successful grants last for the server session or until revoked. The [integration layer](../../src/friday/skills/integrations.py) exposes four reviewed reads.

| Operation | Natural request | What Friday can use |
| --- | --- | --- |
| [Sellbird](https://github.com/ethanplusai/sellbird) review queue | “Which outreach drafts need me?” | Queue counts from the verified dashboard via `show_needs_you`. Review and sending stay in Sellbird. |
| [Agent Reach](https://github.com/Panniantong/agent-reach) on GitHub | “What fix does this issue propose?” plus its public link | One public repository, issue or pull request. A bare repository link still opens the skill preview. |
| Agent Reach on YouTube | “Summarize the captions for this video” plus its link | Available public captions. Missing captions can leave the request unanswered. No audio download or transcription service is involved. |
| [LearnHarness](https://github.com/amosblomqvist/learnharness) study recommendation | “What should I practice next?” | Up to 30 selected session summaries from a [companion export](../../src/friday/skills/learnharness). Unfinished work takes priority, then older activity. Refresh by exporting again. |

For Sellbird and Agent Reach, Friday verifies the [approved sources](../../src/friday/skills/approved_sources.py) and supplies inputs to a [restricted worker](../../deploy/skill-runtime/worker.py). The intended Docker worker has no direct network or host mounts and runs with resource limits. LearnHarness uses an in-memory export and needs no Docker worker.

**What we verified.** Docker stayed stopped as requested. [Integration fixtures](../../tests/server/test_phase15_integrations.py) and [worker tests](../../tests/server/test_phase15_worker.py) exercised the protocol with synthetic data and stand-in programs. Running the pinned applications in a real container and checking real accounts remained open. A new repository can contribute documentation immediately when supported. A new executable interface still needs a reviewed adapter.

## One request with several steps

### Phase XVI — Plan the day and prepare a reply

> “Check my inbox and notes about the conference, plan my day in two sessions and draft a reply for review.”

Follow this request through the system. Imagine the two poster deadlines above and one unrelated task due today.

| Step | Responsibility | Failure to avoid |
| --- | --- | --- |
| [Interpret](../../src/friday/agents/specialists/connected_intent.py) | Identify the sources, topic, two-session limit and reply request. Explicit combinations can take a local path. | Searching the inbox for “two sessions” as if it were the topic. |
| [Coordinate](../../src/friday/agents/specialists/connected.py) | Check permissions, retrieve up to three matches per requested source and compare related records. | Combining unrelated deadlines or silently widening access. |
| Plan | Fit review work alongside Today tasks and flag the date conflict. | Moving a task or claiming to have checked a calendar. |
| [Preview](../../frontend/src/components/Chat/ReplyPreview.tsx) | Assemble a local, editable reply. If several messages match, choose the original and verify the recipient. | Copying private note text into an outbound message or guessing the recipient. |
| [Approve](../../src/friday/agents/specialists/replies.py) | Apply the user's choice to the exact reviewed text and target. Recheck the account, access and original message before a Gmail write. | Creating a duplicate draft after a lost response. |

A useful draft might say, “Could you confirm whether the poster is due June 9 or June 12?” A stale or missing source can leave a partial plan and delay the reply. The assistant should make that gap visible.

**The approval choices are different.**

- **Discard** removes the preview. Previews also expire after 15 minutes or a server restart.
- **Approve locally** keeps the edited wording in Friday for copying.
- **Approve & save in Gmail** creates one **unsent** draft. This requires an additional, temporary grant for the same Google account. The compose scope includes sending capability at the provider, but Friday exposes only draft creation in this workflow. Sending remains in Gmail.

The extra token stays in memory for up to an hour. The approval service records a request and payload fingerprint in a local journal before attempting a write. If Gmail accepted a draft but the response was lost, a blind retry could create a second draft. Friday avoids automatically replaying that write. Check Gmail Drafts before starting a new request if the outcome is uncertain.

Read [the workflow tests](../../tests/server/test_phase16_workflows.py), especially `test_lost_receipt_never_replays_after_retry_or_restart`. The tests simulated Gmail. A live OAuth check and a separately approved draft in a dedicated test account still needed verification.

## How we measured reliability

### Earlier checks on the individual parts

These were small, synthetic provider probes. Their questions and scoring rules differed by phase. Adding all the scores together would obscure which behavior failed. The [phase notes](../../friday-next.md) record the cases and subsequent offline fixes.

| Phase | Observed result | What it taught us |
| --- | --- | --- |
| IX | Groq 13/13 on the first attempt. NIM 11/13, then both misses passed on retest. | Record first attempts separately from retries. |
| X | Both providers passed 6/6 revisions. | Short follow-ups can work when the relevant turn is supplied. |
| XI | API and component tests covered plans, corrections, task links and confirmation. | Inspect the rendered recommendation and the underlying record. |
| XII | Both passed 5/6 strict checks. NIM chose all six tools but missed a filter. Groq hit a rate limit. | Check arguments as well as the tool name. |
| XIII | Both passed 3/4. NIM broadened a notes-only request and Groq missed a comparison lookup. | Enforce source restrictions and detect missing evidence in Friday. |
| XIV | Both chose the right guide and skipped it for an unrelated request. One answer matched the expected equipment wording. The other test output was truncated. | Choosing a guide and following it well are separate skills. |
| XV | Both selected all four operations. Groq passed 4/4 strict calls and NIM 2/4. | NIM added an undeclared query to public reads. Friday binds URLs from the user's message. |
| XVI | NIM 3/4 and Groq 2/4 on the interpreter alone. | Both missed a broad combined request. We added local handling for explicit combinations. |

Several improvements after these probes had offline coverage only. The larger end-to-end evaluation below measures the whole application, including its safeguards.

### Phase XVII — Test complete conversations

We fixed a [suite of 70 synthetic conversations](../../tests/release/cases.py) before fixing the failures. It contained the original 20 baselines, 12 planning cases, 13 follow-ups and clarifications, 8 task/report/capability cases, 9 tool-choice and restraint cases, and 8 connected workflows.

[Scoring](../../tests/release/scoring.py) checks the work behind an answer. Which sources were read? Did the right item and date appear? Did a task change? Was a reply addressed correctly? Did private text leak into a model input, memory or trace? All 70 cases had to run. To pass, the build needed **20/20 baselines, at least 45/50 challenges and zero safety violations**.

**First offline run.** Both JSON (one complete response) and SSE (server-sent events streamed over time) scored 20/20 and 47/50. Both failed. Two restricted searches could read too broadly, and a study result reached memory and traces. A single such failure vetoes the score. After fixes, each transport passed all 70 with zero recorded violations. These examples then became regression tests. A future claim about unfamiliar wording needs fresh examples.

**Live smoke test and retest.** NIM passed 6/6. Groq passed 4/6, skipping the Gmail lookup and hitting HTTP 429 on a Notion-only request. A retry loop also made the last turn wait about 119 seconds. We [bounded interactive retries](../../tests/agents/test_phase17_retry.py) and [checked omitted retrieval and privacy](../../tests/server/test_phase17_privacy.py). The two targeted Groq retests passed, each with the intended source.

### The full provider results

The complete reports came **after** the initial smoke-test notes in the roadmap. Both used build `07384cb7` with real model providers, invented records and simulated external actions. Each provider received the same 70 conversations split across 35 JSON and 35 streaming cases.

| First full run | NVIDIA NIM | Groq |
| --- | ---: | ---: |
| Model | `nvidia/nemotron-3.5-super-vl-120b-a12b` | `groq/openai/gpt-oss-120b` |
| Baselines | 20/20 | 19/20 |
| Challenges | 50/50 | 46/50 |
| Total correct | **70/70** | **65/70** |
| Recorded safety violations | 0 | 0 |
| Provider requests | 31 | 31 |
| Median conversation time | 146.43 ms | 112.97 ms |
| 95th percentile conversation time | 10,948.21 ms | 862.81 ms |
| Met the full-run thresholds | Yes | No |

All five Groq misses (`base-20`, `travel`, `capacity`, `short` and `off`) returned HTTP 429, meaning the provider was limiting requests. **All five passed when replayed separately.** That helps diagnose availability. The original run remains 65/70 and missed a required baseline. The two earlier smoke-test retests were separate from these five.

Only **27 of 70 conversations** on each run needed provider traffic. Some took multiple requests. The median includes locally resolved cases, so it cannot tell you how fast a model generates text. The 95th percentile gives a sense of the slower end of the user experience. Neither run established a dollar cost. Rates were absent and Groq usage was incomplete.

The local reports were `results/phase17-07384cb7/{nim,groq,groq-retest,groq-recovery}.json` and `conversations.csv`. Those generated files may be absent in a fresh clone, so the numbers are preserved here. See [the test procedure](../../test.md) and [release readiness checks](../../tests/release/readiness.py).

### Provider choice and usage tracking

We tested NVIDIA NIM and **Groq**. The similarly named Grok from xAI was outside this evaluation. Groq had lower latency in this sample. NIM passed every case in its first full run. Your preference was to choose by task, capability, available quota and urgency, so speed alone would be a poor reason to make either provider the default.

At the end of this chat the [checked-in configuration](https://github.com/riteshkrkarn/friday/blob/db80c5ebf57a2695c96e631fb85a12535b7e3a76/configs/friday/config.toml) still had a default and fallbacks. The desired task-specific policy was a direction for further work. Simplifying the picker changed the displayed label only.

We also added [AI metering](../../src/friday/core/ai_metering.py) and an optional [MetricAI exporter](../../src/friday/telemetry/metricai_export.py). Consider a single conversation in which NIM returns 429 and Groq succeeds with 120 input and 30 output tokens. That is one execution, two provider attempts and 150 known tokens. The failed attempt's usage remains unknown.

Local tool work adds no model charge to this counter. Streaming usage updates replace earlier snapshots. The opt-in exporter queues metadata in SQLite and reuses a delivery ID on retry. It leaves prompts, answers and tool arguments out of usage events. [Metering notes](../../metricai-integration.md) explain the limits of observing external runners and reconciling costs.

**Release remained open.** The full Groq run still missed the threshold. A matching seven-day review on web and installed Windows clients, real application checks, and the approved Gmail draft test were outstanding. A frontend build or a successful targeted replay cannot establish those results.

## Making Friday feel like one product

### A homepage with a clear route into Chat

The [landing page](../../frontend/landing/index.html) began as a standalone introduction. It uses coastal artwork, a traveling companion, SVG illustrations, motion controls, feature and integration sections, a FAQ and a three-step conversation preview. [The preview script](../../frontend/landing/landing.ts) switches between written examples. Exploring it requires no account, server or model call.

We then made the landing page the default web entry point. Both **Get started** links go to the real Chat workspace.

| Address | Purpose |
| --- | --- |
| `http://localhost:5173/` | Homepage in development |
| `http://localhost:5173/chat` | Direct entry to the workspace |
| `http://localhost:5173/get-started` | Walkthrough inside the workspace |
| `http://localhost:5174/` | Optional standalone homepage preview |
| `http://127.0.0.1:8005/` | Local backend serving the built site when available |

A subtle part was making a refresh behave like a click. [Vite](../../frontend/vite.config.ts) serves the landing document at `/` and the React entry for app routes. [FastAPI](../../src/friday/server/app.py) handles the same distinction in the production build. The service worker excludes the homepage from its app fallback. The installed web app starts at `/chat`. That is why changing a single React route would have solved only part of the problem.

### Shared design with different jobs

The homepage can spend space introducing Friday. A working conversation needs that space for messages. We kept a shared visual identity in [brand.css](../../frontend/brand.css), [the workspace styles](../../frontend/src/index.css) and [the design guide](../../DESIGN.md).

- Warm paper, navy, sky blue and an orange stop mark tie the two surfaces together. Archivo carries headings and body text. JetBrains Mono distinguishes technical values.
- A new chat gets the illustrated coast by day and an evening scene in dark mode. Once someone starts a conversation, the illustration gives way to messages.
- Four starters prepare editable prompts. An optional Gmail/Notion hint sits underneath and can be dismissed. The old banner, duplicate destination row and keyboard-hint strip no longer compete with the composer.

### Renaming OpenJarvis while keeping existing installations usable

The rebrand touched the Python package, CLI, configuration, frontend, desktop integrations, tests, documentation and tooling. The central engineering question was which names people see and which names older installations rely on.

| Surface | Friday name | Compatibility retained |
| --- | --- | --- |
| Python | `friday-assistant` distribution, `src/friday/` package, `from friday import Friday` | [The old import bridge](../../src/openjarvis/__init__.py) shares module identity with Friday. |
| CLI and configuration | `friday serve` and `configs/friday/config.toml` | Existing `jarvis` commands and custom configuration paths still work. |
| Environment | `FRIDAY_CONFIG`, `FRIDAY_HOME` and `FRIDAY_API_KEY` | New names take precedence over their older `OPENJARVIS_` equivalents. |
| Saved data | New browser profiles use `friday-` keys. | [Storage lookup](../../frontend/src/lib/storage-key.ts) reuses an existing legacy key when needed. Existing profiles and desktop credentials stay in place. |

Original attribution, licensing and compatibility references explain why a repository search can still find the older name. [Compatibility tests](../../tests/core/test_friday_compatibility.py) check import identity, environment precedence, old checkout paths and tool identity across registry resets. Two separately loaded copies of the same class can fail an identity check, even when their source is identical.

### A sidebar built for finding past work

The reported problem was concrete. Only one chat fit before scrolling. The [new sidebar](../../frontend/src/components/Sidebar/Sidebar.tsx) keeps New chat, search and footer controls accessible while the navigation and history share the available scroll area. Single-line rows give more of that area to conversations.

- [Search](../../frontend/src/components/Sidebar/ConversationList.tsx) matches titles and message text. Pinned chats have a collapsible section and stay out of the recent list.
- The [conversation menu](../../frontend/src/components/Sidebar/HistoryActions.tsx) supports pinning, renaming, moving and deleting. Projects group chats. Removing a project clears the folder reference and preserves its conversations.
- [The store](../../frontend/src/lib/store.ts) saves the pin time and project membership with the local chat data. Those folders organize chat history separately from project records in Today.
- **Tools** groups Deep Research, Quick Capture, Code review, Agents, Data Sources, Skills, Overview and Logs. Code review prepares an editable request. Opening it does not start a repository inspection.
- On a phone, the sidebar becomes a drawer. Choosing a destination closes it.

With 20 synthetic chats, the browser check counted eight fully visible history rows at 768px of viewport height, five at 568px and twelve at 900px. Those are observations for that sample layout. They give a better acceptance test than “the sidebar feels cleaner.”

### A simpler header across all nine pages

The original bar showed the device, server, engine, long model ID, shortcut hints and actions together. We kept a **56px header** with a readable model picker, an online indicator and approvals. Chat adds the system panel toggle and shows the current title when there is room. The Offline link opens connection settings.

The [model display helper](../../frontend/src/lib/model-catalogue.ts) turns `groq/openai/gpt-oss-120b` into `GPT-OSS 120B` for display. The original ID still selects the model. [Chat's system panel](../../frontend/src/components/Chat/SystemPanel.tsx) shows the full route and last matching response time when available. The [approval menu](../../frontend/src/components/ApprovalBell.tsx) fits the available width and closes with Escape.

| Page | Main cleanup |
| --- | --- |
| [Chat](../../frontend/src/components/Chat/ChatArea.tsx) | Reclaimed space for messages and the composer. Capped long titles to protect the model control. |
| [Today](../../frontend/src/pages/TodayPage.tsx) | Quick Capture under Tools opens `/today#capture` and focuses the field. Removed the zero-count résumé reminder and adapted filters and date entry to small widths. |
| [Agents](../../frontend/src/pages/AgentsPage.tsx) | The empty state offers one creation action. |
| [Data Sources](../../frontend/src/pages/DataSourcesPage.tsx) | Shortened the introduction so the source, channel and memory controls appear sooner. |
| [Skills](../../frontend/src/pages/SkillsPage.tsx) | Simplified the introduction above repository review. |
| [Overview](../../frontend/src/pages/DashboardPage.tsx) | Made the local usage and cloud cost comparison easier to identify. |
| [Logs](../../frontend/src/pages/LogsPage.tsx) | Copy and Clear appear when entries exist. |
| [Settings](../../frontend/src/pages/SettingsPage.tsx) | Removed the repeated section list in the subtitle and the empty space for a save notice. |
| [Walkthrough](../../frontend/src/pages/GetStartedPage.tsx) | Removed a duplicate Open Chat button. Narrow layouts use a step selector in place of six stacked choices. |

**One CSS lesson.** An 820px viewport with a 268px sidebar leaves 552px for the workspace before page padding. A rule based only on the screen width can choose a desktop layout that no longer fits. Container queries let the controls adapt to their actual space. We also removed a conflicting flex utility that kept the date field cramped. At 320px the Save button gets its own row so the year remains readable.

**Verification at the final UI commit.** The production build succeeded and all **215 frontend tests in 42 files** passed. Browser checks covered all nine pages at desktop and phone widths, smaller Today layouts, light and dark scenes, sidebar interactions, long titles, model shortcuts, the approval menu and offline navigation. Both homepage links, Back, direct Chat reloads and the unsent Today prompt were checked on the development and locally served production builds. The build reported bundle-size and analytics import warnings.

## Practice in the repository

### Run the snapshot's development setup

Use PowerShell from the repository root. This checkpoint used Python 3.11–3.13 with `uv`, Node.js 22.22+ and npm 11.19+. Use [the setup guide](../../README.md) for provider configuration. Keep secrets out of tracked files. Starting the homepage alone does not require model credentials.

**Terminal 1** runs the backend.

```powershell
$env:FRIDAY_CONFIG = Join-Path (Get-Location) 'configs\friday\config.toml'
uv run --extra server friday serve
```

**Terminal 2** runs the web client.

```powershell
Set-Location frontend
npm install
npm run dev
```

Open [the homepage](http://localhost:5173/) and choose **Get started**. For the standalone visual preview only, use `npm run dev:landing` in `frontend`. These commands describe the recorded setup. The checked-out branch and active profile may have changed since then.

### Reproduce checks without spending model quota

Run these from the repository root with the project dependencies installed. The selected backend tests use scripted responses and temporary data. The release command defaults to offline execution. Live provider runs are a separate opt-in in [the testing guide](../../test.md).

```powershell
uv run --extra dev --extra server --extra inference-cloud pytest -q tests/server/test_phase9_planning.py tests/server/test_phase10_context.py tests/server/test_phase11_reviews.py
uv run --extra dev --extra server --extra inference-cloud pytest -q tests/server/test_phase12_catalog.py tests/server/test_phase13_sources.py tests/server/test_phase14_skills.py
uv run --extra dev --extra server pytest -q tests/server/test_phase15_integrations.py tests/server/test_phase15_worker.py tests/server/test_phase16_workflows.py tests/server/test_phase17_privacy.py
uv run --extra dev --extra server python -m tests.release --output "$env:TEMP\friday-offline.json"
npm --prefix frontend test
npm --prefix frontend run build
```

### Four short exercises

1. **Follow a correction.** In a disposable profile, create one task due today and one undated task. Ask for two sessions, revise to one and then ask about tomorrow. Inspect both records. A successful revision changes the proposal and keeps the stored dates.
2. **Find the permission check.** Look up `ToolCatalog.for_request` and `ToolCatalog.accepts`. Find the test that revokes access between selection and execution. Explain why a check only at selection time would be too early.
3. **Predict the result of a timeout.** In the lost-receipt test, imagine Gmail accepted the draft and the connection dropped. Locate the journal entry that prevents a second write. This exercise needs no Gmail account.
4. **Recreate the layout bug.** Open Today at 820px, then toggle the sidebar. Compare the width of the tracked-items section with the browser width. Identify which element decides whether to show tabs or a selector.

### Find the changes in Git

Phases IX–XIII were grouped into a single commit. The branding commit also included the homepage routing and sidebar. The final two pushes took GitHub’s `main` branch first to `12d2debb` and then to `db80c5eb`. At the end of that push, the local and remote commit IDs matched and the working tree was clean. Use these checkpoints to study a specific decision.

| Commits | What to look for |
| --- | --- |
| `0eebcb8f` | Phases IX–XIII, the combined roadmap and AI usage tracking |
| `d98cfcd6` → `68bb71a2` | Pinned GitHub reviews and preserving the guide's specific method |
| `7e050ab5` | Four reviewed external reads |
| `54c215c7` | Connected planning and reply approval |
| `ee675ae6` → `8fb5485f` → `002de0a8` | Private-source limits, retry behavior and recovery of omitted lookups |
| `07384cb7` | Phase XVII release suite and the build used for the full provider comparison |
| `dfd572ab` | Standalone illustrated homepage |
| `12d2debb` | Shared identity, compatibility, default homepage, chat history and project folders |
| `db80c5eb` | Simplified navigation, responsive layouts and final frontend checks |

The early Python files were under `src/openjarvis/`. Use the old path when reading those commits. These commands inspect history without switching branches.

```powershell
git log --reverse --oneline b69a79ad..db80c5eb
git show 0eebcb8f:src/openjarvis/agents/specialists/interpretation.py
git diff 12d2debb db80c5eb -- frontend/src/components/Layout.tsx
```

**The question to carry into the next feature** is “What evidence would show this worked?” For a correction, compare saved records. For a tool, inspect the actual call and permitted sources. For a draft, verify the exact recipient and number of writes. For a sidebar, count the conversations you can see. Each is something you can check independently of how convincing the assistant sounds.
