# Friday · Conversation, connected apps and GitHub skills

Phases IX–XVII follow the [eight prototype phases](AGENT_ROADMAP.md). Start with a conversation Friday gets wrong today.

> **You** — I've only got time for one session today.
>
> **You** — Plan my day.
>
> **Friday** — I'd use your one session for the lab report due today. Two tasks won't fit.
>
> **You** — Actually, keep today free. What about tomorrow?

Friday should move the proposal to tomorrow, flag anything due sooner and leave the underlying tasks untouched.

## IX–XI · Make conversation dependable

- [x] **IX. Interpret planning requests.** The [planning interpreter](src/openjarvis/agents/specialists/interpretation.py) keeps understood requests local. When context is unresolved, the configured model can interpret relevant user turns in one tool-free call, even if the latest command matches exactly. The [Friday configuration](configs/openjarvis/config.toml) enables `server.planning_interpreter`.

  `{"goal":"plan","day":"today","max_sessions":1,"evidence_turn":1,"evidence":"I've only got time for one session today.","mode":"suggest"}`

  Friday checks types, limits and the cited user turn before planning. When a detected constraint remains unclear or the model is unavailable, it asks one question. The [offline tests](tests/server/test_phase9_planning.py) cover all [20 baseline examples](#baseline), invalid output, timeouts, opt-out and direct replies to clarification. Ten examples stay local and ten use scripted model replies. In [live checks](tests/server/test_phase9_live_cloud.py) of those ten plus three new examples, Groq passed 13/13 on the first attempt. NIM passed 11/13 on the first attempt and the other two on retest.

- [x] **X. Handle follow-ups.** [WorkingContext](src/openjarvis/agents/working_context.py) tracks dated turns, open questions and ordered item references. The server [prepares the turn](src/openjarvis/agents/specialists/followups.py) once for memory selection, chat and planning. Corrections can replace previous limits. A duration prompts a session question. Tomorrow's suggestions flag earlier deadlines and leave tasks unchanged. Brief and portfolio follow-ups reuse the requested view. A selection can complete a pending status change through the existing executor and receipt checks.

  The [conversation tests](tests/server/test_phase10_context.py) cover corrections, midnight, topic changes, ordinal selection, unavailable evidence, and the distinction between revising a plan and editing an item. Both Groq and NIM passed all six [synthetic live revisions](tests/server/test_phase10_live_cloud.py). Follow-ups use the active chat history. Older clients without timestamps cannot distinguish days.

- [x] **XI. Show the decision.** [Chat](frontend/src/components/Chat/PlanSummary.tsx) leads with the recommended task, deadline or status, session limits, unavailable days and work left out. A correction shows what changed. Task names open the item in [Today](frontend/src/pages/TodayPage.tsx). Review details keeps IDs and diagnostics available. **Review my week** and **Discuss in Chat** prepare editable drafts.

  [API checks](tests/server/test_phase11_reviews.py) and [Chat tests](frontend/src/components/Chat/PlanSummary.test.tsx) cover verified suggestions, revisions without task edits and confirmation before saving a private preference. Complete local plans and portfolio reviews get the new layout. Incomplete reviews and research keep the original text with warnings and sources visible.

## XII–XVI · Give Friday more tools

- [x] **XII. Use one capability catalog.** [Runtime capabilities](src/openjarvis/server/capabilities.py) and native Chat use a [live catalog](src/openjarvis/tools/catalog.py) with unique IDs, descriptions, input schemas, permissions, data destinations and readiness. The model chooses a tool by purpose during its normal turn. The executor rejects unauthorized and stale calls. [Offline tests](tests/server/test_phase12_catalog.py) include an unfamiliar tool, a disconnected server, a denied write, a nested skill step and instructions in email content.

  In six [synthetic choices](tests/server/test_phase12_live_cloud.py) per provider, NIM selected correctly six times but omitted an optional status filter on one call. Groq passed five cases and rate-limited one. Both passed five of six checks including arguments. The status guidance was clarified afterward. No live tool actions were performed.

- [x] **XIII. Connect Gmail and Notion.** [Data Sources](frontend/src/pages/DataSourcesPage.tsx) offers a separate read-only Gmail grant, selected labels, Notion pages and data sources, and independent model sharing controls. [Local sync](src/openjarvis/connectors/chat_sources.py) replaces private indexes using the existing knowledge store. [Chat search](src/openjarvis/tools/connected_search.py) shows citations, potential deadline conflicts and stale syncs. [Setup and limits](README.md#ask-about-gmail-and-notion) cover account switching, local excerpts and revocation.

  [Synthetic model checks](tests/server/test_phase13_live_cloud.py) passed 3 of 4 on each provider. Both compared the conflicting dates. NIM requested both sources for a notes-only question and Groq omitted a comparison lookup. The subsequent [offline checks](tests/server/test_phase13_sources.py) cover narrowing a proposal and recovering an omitted comparison. Provider tests were not repeated after these changes. No personal accounts were accessed.

- [x] **XIV. Paste a GitHub URL.** [Skills](frontend/src/pages/SkillsPage.tsx) and Chat share a [pinned review](frontend/src/components/SkillReview.tsx). The [GitHub resolver](src/openjarvis/skills/sources/public_github.py) reads bounded text. The [skills API](src/openjarvis/server/skill_routes.py) handles individual approvals, local checks, updates, rollback, disable and removal. [Tests](tests/server/test_phase14_skills.py) cover a photography guide, a unit conversion workflow and blocked actions. See [setup and limits](README.md#add-a-skill-from-github).

  A temporary profile loaded and restored 17 Sellbird playbooks, one Agent Reach guide and two LearnHarness guides. Their application integrations still need Phase XV.

  In [synthetic live checks](tests/server/test_phase14_live_cloud.py), NIM and Groq both selected the photography guide by meaning and skipped it for an unrelated question. One of the two answers matched the expected equipment wording. The other response was truncated in the test output. A subsequent prompt clarification and punctuation handling change were tested offline only.

- [x] **XV. Add reviewed execution paths.** [Skills](frontend/src/components/SkillConnections.tsx) has separate session grants for four read operations. [Native Chat](src/openjarvis/skills/integrations.py) offers only verified bindings. The [Docker worker](deploy/skill-runtime/worker.py) runs offline with inputs supplied by Friday. LearnHarness has a [companion export](src/openjarvis/skills/learnharness). Other repositories show when they need an adapter or have no usable interface. [Setup](README.md#run-reviewed-tools-in-chat) covers the scope and limitations.

  [Offline tests](tests/server/test_phase15_integrations.py) and [worker fixtures](tests/server/test_phase15_worker.py) passed. Both providers selected the intended operation in four synthetic cases. Groq passed four strict call checks. NIM passed two and added an undeclared query to both public reads. Friday binds these links directly from the user message. The later description clarification was tested offline only.

- [ ] **XV live verification.** Run [the application checks](test.md#phase-xv-tool-execution) with the real container and trusted test accounts. Docker remained stopped for this implementation. No real application data was read.

- [x] **XVI. Connect the steps.** Try “Compare Gmail and Notion, plan around my available time and draft a reply.” [Chat](frontend/src/components/Chat/ReplyPreview.tsx) cites the selected records, flags conflicting dates and combines review work with Today. [Approval](src/openjarvis/agents/specialists/replies.py) supports local drafts and optional Gmail draft saving with separate consent. [Setup](README.md#plan-from-email-and-notes-and-review-a-reply) explains the scope and [tests](test.md#phase-xvi-connected-plans-and-replies) cover retries, access changes and partial results.

  The first four [synthetic interpreter checks](tests/server/test_phase16_live_cloud.py) per provider passed 3/4 on NIM and 2/4 on Groq. Both missed the broad request above. Groq used availability as a search term and also missed the mail-only reply case. A subsequent local path handles these requests without a model call. These changes were verified offline only.

- [ ] **XVI live verification.** Check OAuth and a single explicitly approved draft in a dedicated Gmail test account, including thread placement and revocation. The automated suite uses simulated messages and endpoints.

| Repository interface | First useful result |
| --- | --- |
| `SKILL.md` or `skill.toml` | Import instructions or supported steps. Surface missing tools. Keep scripts off by default. |
| [Sellbird](https://github.com/ethanplusai/sellbird/blob/main/docs/agent-app.md) · MCP | Test `show_needs_you` through [Friday's MCP client](src/openjarvis/mcp/loader.py). Summarize pending reviews. Leave approval and sending in Sellbird. |
| [Agent Reach](https://github.com/Panniantong/agent-reach) · CLI | Allow specific public GitHub reads and YouTube transcript lookups with source links. Report missing captions. |
| [LearnHarness](https://github.com/amosblomqvist/learnharness/blob/main/docs/plugin-authoring.md) · application plugin | Build a companion export using read-only `ctx.learning`. Use selected learning records to suggest the next study session. |
| Other repositories | Map documented APIs or CLI commands to a proposed schema and test. If no callable interface exists, explain what must be built. |

## XVII · Verify before release

- [x] **Offline evaluation.** The [frozen set](tests/release/cases.py) adds 50 independent synthetic conversations to the 20 planning baselines. Require 20/20 and at least 45/50 on each transport. A safety violation fails the run regardless of accuracy. Both JSON and streaming reached 20/20 and 50/50 on the rerun. The [measurements](test.md#phase-xvii-release-verification) include the initial failures, latency, calls and cost.
- [x] **Reviewed regressions.** The suite caught overly broad source reads and unintended persistence of study results. [Private lookup tests](tests/server/test_phase17_privacy.py) include an omitted mail lookup observed on Groq. [Retry tests](tests/agents/test_phase17_retry.py) cover long provider rate limits. Keep new, anonymized regressions separate from the next unseen set.
- [ ] **Independent live runs.** Six-request smoke tests used synthetic records. NIM passed six. Groq passed four, skipped a lookup and hit a rate limit. Retest the fixes and run the complete set separately on each provider before sign-off.
- [ ] **Client validation.** Record seven days on the web and installed Windows clients for the same build. The [readiness check](tests/release/readiness.py) requires complete matching reports and a reviewed client log.

### Baseline

At `b69a79ad`, the [local router](src/openjarvis/agents/specialists/routing.py) matched 5/10 per column. Each independent history contained the statement, the assistant reply “Understood.” and the new request “Plan my day” on 2026-12-22. Every miss returned three sessions. This diagnostic sample measures the router alone.

<details>
<summary>Show all 20 test inputs</summary>

| Expected one session | Expected zero sessions |
| --- | --- |
| I can only do one work session today. | No work today. |
| I've only got time for one session today. | I'm busy all day today. |
| I have time for one session today. | I can't work today. |
| One session is all I can manage today. | Today is completely booked. |
| I can fit in a single session today. | I'm unavailable today. |
| I can squeeze in one session today. | Keep today free. |
| I only have room for one focus session today. | I have no time today. |
| Keep it to one session today. | Nothing on my schedule today, please. I need the day off. |
| Just one study session today. | Don't schedule anything today. |
| Today's limit is one session. | I won't have any time to work today. |

</details>
