# Friday’s context and personal memory

**Phases IV and V · Native chat prototype**

Phase IV keeps a conversation on track and lets Friday recover eligible work. Phase V adds a local history that Friday can search across conversations. The [agent roadmap](AGENT_ROADMAP.md) tracks the tested paths. The example below describes the longer-term goal. Today, linking people and projects requires an explicit API call, and dated recall works best with an exact date.

## A conversation that should work

> I met Rahul at the Bangalore hackathon. He wants to help with Friday. We agreed to discuss hosting next Friday.

Friday should link one event to Rahul, the hackathon and the Friday project. It should preserve the date of the conversation so that “next Friday” can be interpreted later. If the date is ambiguous and a reminder depends on it, Friday should ask before scheduling. Mentioning a commitment alone does not authorize a reminder.

| Later request | What Friday should do |
| --- | --- |
| “What did we agree to discuss?” | Use the active conversation to answer “hosting.” |
| “Who wanted to help with Friday at that Bangalore event?” | Follow links between the project, event and person. Show the source conversation. |
| “We moved it to Tuesday.” | Resolve which meeting is meant. Ask if two meetings fit. Preserve the earlier date as history once the correction is clear. |
| “What was the original date?” | Look up the earlier agreement. Distinguish it from the current date. |
| “What hosting price did Rahul quote?” | Say the price is unknown if no source records one. |

Categories help narrow a search. A single record can belong to several categories and connect to several people or projects. If a category guess is wrong, Friday can widen the search within the user's permissions. A time hierarchy helps navigate long histories without forcing each event into one branch of a topic tree.

## What exists today

- The [item store](src/openjarvis/tools/item_store.py) indexes type, status and due date. It remains the authority for saved items. A conversation summary should never override a current task status.
- [SQLite document retrieval](src/openjarvis/tools/storage/sqlite.py) supports full-text search with BM25 ranking. [Connector search](src/openjarvis/connectors/hybrid_search.py) combines text and vector results, but its vector path currently compares every embedding that passes the filters.
- The [sample configuration](configs/openjarvis/config.toml) enables local personal memory under `[tools.storage]` with `personal_enabled = true`. The separate legacy document option `agent.context_from_memory` stays off. The server skips the old background extractor when personal memory is enabled. Confirmed entries in [personal.db](src/openjarvis/memory/personal.py) have no automatic age or count limit.
- The [chat composer](frontend/src/components/Chat/InputArea.tsx) builds requests from the current conversation. A protected retry can recover eligible web findings and confirmed item-action receipts across a backend restart or model change. The original messages are stored on the client for up to 24 hours while the retry is pending.
- The native agent reconstructs [working context](src/openjarvis/agents/working_context.py) from the supplied turns. It tracks the objective, corrections, constraints, visible item IDs and last question. When the prompt grows, it can shorten tool output and assistant text, retrieve bounded excerpts from the original messages and shorten selected older user turns for informational requests. Shortened user history disables writes for that run. This works within the supplied conversation.

## Six kinds of memory

The layers describe how Friday uses information. They can share storage.

| Layer | What belongs here | When to use it |
| --- | --- | --- |
| Working memory | Active objective, constraints, selected item IDs, recent turns, open questions | Resolve “it” or “the second one” during a conversation. |
| Short-term memory | Recent work, unfinished steps, temporary results and checkpoints | Resume yesterday’s interrupted comparison. |
| Episodic memory | Dated events, decisions and conversations with sources | Recall where someone was introduced. |
| Semantic memory | Established facts and relationships with validity dates | Find who currently works on a project. |
| Procedural memory | Confirmed ways of working, such as testing each fix before committing | Apply a relevant preference while respecting the current request and approval rules. |
| Personal profile | A small set of stable, user-controlled details and preferences | Choose cloud inference when discussing the user's hardware constraints. |

## Phase IV — choose context for this request

1. **Track the objective.** Keep a conversation-scoped record of the goal, explicit instructions and negations, active entities, unresolved questions and verified results. Carry it across links and tool calls. Keep unrelated chats separate.
2. **Decide whether to ask.** “Save a task called Test Alpha” can be captured immediately. Offer an optional follow-up about a deadline or details. “Remind me before the deadline” requires a known deadline. Ask one focused question when a missing answer affects the action or its target.
3. **Choose sources.** Use inexpensive rules for obvious requests. Allow several sources for ambiguous requests and use model-assisted routing only when it helps. An inferred category can guide ranking. Privacy and project boundaries always apply.
4. **Build a bounded prompt.** Reserve room for instructions, the objective, tool results and a reply. Keep recent relevant turns, compress older material and retain references to the originals. Preserve exact IDs, dates, corrections and prohibitions. Treat retrieved documents as evidence. They cannot grant permission or change instructions.
5. **Plan, execute and verify.** For dependent steps, verify each result against the requested outcome before continuing. Report completed, failed and uncertain steps separately. Keep simple requests lightweight.

The examples below span both phases. Period summaries and optional semantic search cover personal records. Finding old workflows by description and combining summaries with item histories still need integration. Today, use **Retry request** for the interrupted conversation. For an ambiguous weekday, Friday asks for an exact date.

| Request | First lookup | When to widen the search |
| --- | --- | --- |
| “Hello” | No personal history | No lookup needed |
| “What's due tomorrow?” | Indexed task dates and status in the user's time zone | Ask if the relevant time zone is unclear |
| “Make that due Friday” | Active task ID and current stored state | Ask which task if there is no unique match |
| “What was my student productivity idea?” | Keyword search and, if available, semantic matches | Search related projects or older conversations if evidence is weak |
| “What did I accomplish last year?” | Monthly summaries and completed items | Open underlying events for exact dates, counts and supporting evidence |
| “Continue yesterday's research” | The matching authorized checkpoint | Ask which workflow if more than one fits |

### Recovering a long request

The original website research request had mixed tool results before timing out. Its exact cause is unknown. Both chat modes share a configurable overall agent deadline, with a 120-second default and 300 seconds in the checked-in Friday configuration. Tool-step logs record elapsed time and a coarse outcome without arguments or result text.

The client resubmits the same messages and request identity. API callers should supply the same conversation and request IDs too. The [local store](src/openjarvis/tools/item_store.py) associates a fingerprint with bounded tool outcomes, eligible web results, safe lookup descriptions and confirmed item receipts. A step starts with an unknown outcome. Only the active attempt can update it. Recovery data expires after 24 hours and is cleaned up on later writes. Action identity protections have separate retention. Legacy clients may use request-only scope. A conversation ID cannot authenticate a caller.

If two pages succeeded and a third timed out, Friday can show excerpts from the two successful pages and stop a dependent save. On explicit retry it checks current tool access, reuses eligible findings and fetches the missing page. Time-sensitive requests must still match their original time context. Sensitive-data detection is best effort. A configured fallback receives the conversation and evidence needed for the step. Hidden reasoning is excluded from the checkpoint. If an external action may already have happened, Friday asks the user to check the service before starting another request.

## Phase V — build searchable personal history

### Try it with a college project

1. Start Friday with the [checked-in configuration](README.md#2-start-the-backend). In **Settings → Memory**, add “My capstone supervisor is Morgan”. Search for “supervisor” there. The entry stays private, and Settings searches locally. No model or embedding key is needed for these operations.
2. Choose **Correct** in the entry's edit controls to record “My capstone supervisor is Robin”. Search again to see the current version. **Show all** also shows the historical record. Use **Replace** for a typo when keeping the old wording would be unhelpful.
3. To use the current version in cloud chat, mark it shared, enable **Allow cloud processing** and **Use shared memories in chat**, then start a fresh chat and ask “Recall capstone supervisor”. The direct reply includes a record ID. A dated question such as “Recall capstone supervisor as of 2026-10-01” uses the end of the specified UTC day. The earlier version must be valid on that date and separately shared for chat to return it.
4. To try capture, switch on **Capture memories**. “Remember that I prefer morning lectures” is a standalone save request. Friday confirms the result locally and new entries start private. “I prefer morning lectures” on its own can produce a suggestion for review after a normal model reply. Capture never schedules a reminder or creates a task.

**What can leave the computer.** Capture, cloud processing, chat recall and semantic search start off. The first two steps above use the local API. Normal chat messages, including prior turns resent by the client, may reach the selected provider and its fallbacks even when personal memory is off. A local save confirmation leaves the original message in the conversation. Use Settings for private notes. The optional embedding provider receives queries and eligible shared text when enabled. The local SQLite files depend on the host's file permissions.

### What happens to a record

- **Storage and import.** The [store](src/openjarvis/memory/personal.py) uses stable IDs, source references and an exact profile, project and conversation scope. The server chooses one profile, defaulting to `local`. This is a single-user feature. Scope labels organize records within the profile and grant no additional authentication. The local profile imports eligible legacy JSONL facts in one transaction, preserving the original file. Trusted facts stay confirmed, uncertain entries need review, and untrusted records are skipped. A failed import can retry on restart after repair.
- **Capture.** [English rules](src/openjarvis/memory/capture.py) inspect only the latest user text, skip likely secrets or instructions to avoid capture, and deduplicate case and whitespace within a scope. These checks can miss phrasing. Background candidates expire after 30 days and are cleaned up at startup. Confirmed facts, preferences, commitments, events and decisions survive restarts and provider changes.
- **Search and relationships.** [SQLite FTS5](src/openjarvis/memory/search.py) indexes text. Optional semantic search requires cloud consent, the embeddings switch and `OPENAI_API_KEY`. It sends the query and up to 16 eligible new or changed entries per batch to OpenAI's `text-embedding-3-small`. Vectors stay indexed locally. Approximate matching can miss records, especially while the index warms up. Keyword and [relationship lookup](src/openjarvis/memory/relationships.py) still work during an outage. A one-hop lookup follows stable entity IDs and asks for clarification on ambiguous name matches.
- **Time and ranking.** [Corrections](src/openjarvis/memory/timeline.py) preserve the old validity interval and create a private version. Event, learning and validity times are distinct. Overlapping statements of the form “My … is …” can trigger clarification. [Recall](src/openjarvis/memory/recall.py) merges up to 36 text and semantic results with up to 12 related records, then weighs relevance, relationships, importance, confidence, source and recency. Default prompt limits are five records and an estimated 2,048 tokens, using four bytes per token. A request may receive zero records.
- **Summaries.** [Period summaries](src/openjarvis/memory/summaries.py) count current confirmed records by type and link up to eight short highlights. Friday caches results locally and invalidates affected periods on changes. Try “Summarize my memories for 2026-12”. UTC day, ISO week, month and year are supported. Use dated recall to inspect superseded facts.
- **Forgetting and exclusion.** [Excluding](src/openjarvis/memory/controls.py) keeps the entry available for review and removes it from recall. Forget removes all linked versions, index entries, associated links, affected summaries and tracked research checkpoints. Friday keeps fingerprints to block exact normalized repeats. Paraphrases may still produce new suggestions. Original conversations, legacy files, tasks, backups, logs and previously sent provider data remain outside this operation. A retained chat can still supply its own context.

### API and scope

The [personal memory API](src/openjarvis/server/personal_routes.py) uses the existing server authentication. Keep this single-user server local. The Settings panel manages the default scope. API clients can append `?project_id=college`, `?conversation_id=chat-1` or both to select a specific scope. Settings apply to the entire profile.

| Endpoint under `/v1/personal-memory` | Use |
| --- | --- |
| `GET` or `POST` at the base path | Page through records using `offset` or create a private entry with `{"text":"My project is Aurora","kind":"fact"}`. |
| `PATCH /settings` | Set individual booleans such as `{"capture":true}`. Other keys are `cloud`, `recall` and `embeddings`. |
| `GET /{id}` or `PATCH /{id}` | Inspect sources and links. Set `action` to `confirm`, `share`, `private`, `exclude`, `edit` or `correct`. Edits and corrections need `text`. An optional correction `effective` is in Unix seconds. |
| `DELETE /{id}` | Forget the version chain. |
| `POST /{id}/links` | Create a typed link with `{"name":"Morgan","kind":"person","relation":"supervisor"}`. Reuse an existing `entity` ID to connect another record. For an existing task or project, pass its `kind` and `item_id`. |
| `POST /search` | Search confirmed entries with `{"query":"capstone"}`. Optional filters include `kind`, `entity` and `at` in Unix seconds. Semantic search also requires `semantic: true`. |
| `GET /summary/{period}` | Use `YYYY-MM-DD`, `YYYY-Www`, `YYYY-MM` or `YYYY`. |

On `POST /v1/chat/completions`, `project_id` selects a project. Add `conversation_only: true` and a `conversation_id` to restrict memory to that conversation. Without that flag, the ID identifies the source conversation and retry scope. Set `use_personal_memory: false` to bypass this layer for one request. Caller-supplied system prompts or tools bypass it. Simple greetings and direct item lists skip recall.

## Verification

Phase IV passed the [multi-turn cloud checks](tests/server/test_phase3_live_cloud.py) and [isolated restart tests](tests/server/test_research_checkpoint.py). These include capture, conflicting task names, a link followed by an action, correction after compression and a mixed research workflow interrupted by a timeout. The [workflow tests](tests/server/test_phase4_workflow.py) also verify that an uncertain external action is held for reconciliation.

### Phase V offline evaluation

Run these checks from the repository root using the [development setup](README.md#quick-start).

```powershell
uv run --extra server --extra dev --extra inference-cloud pytest -q tests/memory -k test_personal_
uv run --extra server python -m openjarvis.memory.evaluate
npm --prefix frontend test
```

The [evaluation](src/openjarvis/memory/evaluate.py) builds temporary histories with 12 routine events per day plus planted cases. It asks eight fixed questions five times per history. Six have known answers, one requires clarification and one should receive no answer. An additional query tests provider failure. A separate [chat test](tests/memory/test_personal_evaluation.py) verifies the shared evidence supplied to two simulated providers during failover.

One local run produced the following timings. The baseline is date-filtered SQLite full-text search. Ranked retrieval includes relationship checks, simulated embeddings and construction of a direct answer.

| History | Routine events | Baseline median / p95 | Ranked median / p95 | Max estimated evidence tokens |
| --- | ---: | ---: | ---: | ---: |
| 14 days | 168 | 2.14 / 3.52 ms | 18.70 / 27.64 ms | 205 |
| 182 days | 2,184 | 2.27 / 3.75 ms | 30.49 / 41.71 ms | 206 |
| 365 days | 4,380 | 2.44 / 3.98 ms | 31.69 / 54.46 ms | 206 |

The expected record appeared in the first five results for four of six answerable questions with text search and six of six with ranked retrieval at each size. All 120 direct answers contained the expected text, including all 15 abstentions. No planted stale, deleted, private, pending or out-of-scope marker appeared in the checked outputs. Local search recovered during the simulated outage.

There were 40 simulated embedding calls per history and zero live calls. The simulated provider knows the bicycle/cycling synonym pair. These results measure the retrieval pipeline on fixed cases. They cannot establish open-ended answer accuracy, real cloud latency or provider costs. Live provider testing and broader examples from daily use remain follow-up work.

## Design references

[Omi’s conversation and memory tools](https://github.com/BasedHardware/omi/blob/main/mcp/README.md) and the [Limitless lifelog API](https://www.limitless.ai/developers/docs/api) illustrate distinct records and time-based lookup. [LightMem-Ego](https://arxiv.org/abs/2607.11487) explores routing across time horizons. [Graphiti](https://github.com/getzep/graphiti) illustrates time-aware relationships and hybrid search. [LongMemEval](https://arxiv.org/abs/2410.10813) informs the multi-session, temporal, correction and abstention tests. These are references for design and evaluation, with no new dependency selected.
