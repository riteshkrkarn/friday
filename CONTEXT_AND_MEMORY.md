# Friday’s context and personal memory

**Design direction for Phases IV and V · 14 December 2026**

Friday should understand a follow-up in the current conversation and find the right detail from a year ago without sending a year of history to a cloud model. Phase IV builds the part that decides what a request needs. Phase V builds the personal history it can search. The [agent roadmap](AGENT_ROADMAP.md) tracks implementation. The behavior below is planned unless identified as existing.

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
- The [sample configuration](configs/openjarvis/config.toml) disables automatic context injection. When enabled with the memory service, [chat](src/openjarvis/server/routes.py) requests the fact list and [context selection](src/openjarvis/tools/storage/context.py) favors recent trusted facts within a budget. The [default settings](src/openjarvis/core/config.py) cap stored facts at 1,000, with the oldest evicted. This can lose a long-standing preference.
- The [chat composer](frontend/src/components/Chat/InputArea.tsx) builds requests from the current conversation. A protected retry can recover eligible, bounded web findings and confirmed item-action receipts for 24 hours, even after a server restart or model change. Other workflow steps and uncertain actions still require reconciliation; see the [roadmap](AGENT_ROADMAP.md) for the limits.
- The native agent can search bounded excerpts of earlier messages within the current request. Under prompt pressure it can shorten selected older user messages for clearly informational requests, with writes blocked during that run. It does not yet maintain a general conversation state or searchable long-term personal memory.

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

| Request | First lookup | When to widen the search |
| --- | --- | --- |
| “Hello” | No personal history | No lookup needed |
| “What's due tomorrow?” | Indexed task dates and status in the user's time zone | Ask if the relevant time zone is unclear |
| “Make that due Friday” | Active task ID and current stored state | Ask which task if there is no unique match |
| “What was my student productivity idea?” | Keyword search and, if available, semantic matches | Search related projects or older conversations if evidence is weak |
| “What did I accomplish last year?” | Monthly summaries and completed items | Open underlying events for exact dates, counts and supporting evidence |
| “Continue yesterday's research” | The matching authorized checkpoint | Ask which workflow if more than one fits |

### Recovering a long request

The reported website research request had mixed tool results before timing out. The streamed agent path has a configurable overall deadline, with a 120-second default and 300 seconds in the checked-in Friday configuration. The cause of that incident is unknown. Tool-step logs now record elapsed time and a coarse outcome without arguments or result text; they do not identify every provider or network failure.

The current checkpoint stores eligible web results and minimal confirmed item-action receipts, plus safe descriptions of failed web lookups. New frontend retries are scoped to the conversation and request and expire after 24 hours; legacy request-only clients retain their earlier behavior. Conversation IDs are not authentication. Broader checkpointing of objectives and other workflow steps remains planned. Keep only the information needed to resume, exclude credentials and hidden model reasoning, and respect cancellation.

If two sites succeeded and a third timed out, show the two sourced findings and offer to resume the missing work. Reuse results while they are valid. Apply bounded retries with backoff to transient failures and use a compatible, permitted fallback provider where appropriate. Reconcile uncertain writes before any replay. A model switch must preserve the objective, permissions and completed work.

## Phase V — build searchable personal history

The local Friday backend owns memory independently of the inference provider. Start with SQLite tables for facts, events, entities, relationships and source references. Keep the existing task store authoritative. No local language model or separate graph server is required for this design.

| Step | Planned work |
| --- | --- |
| 5.1 · Storage | Assign stable IDs and user, conversation and project scope. Preserve existing trusted facts and source references during migration. Replace blanket oldest-first eviction with retention rules that protect confirmed preferences. |
| 5.2 · Capture | When enabled, extract candidate facts, decisions and commitments in the background from new or changed material. Deduplicate repeats, distinguish user statements from inferences and keep uncertain claims out of trusted recall. |
| 5.3 · Search | Index names and text with SQLite FTS5. Use optional cloud embeddings for permitted records and keep the vector index local. Recompute changed records only. Keep keyword and structured search available during an embedding outage. |
| 5.4 · Relationships | Link people, events, projects, tasks and decisions by ID. Follow a limited number of relevant links. Keep people with the same name separate until identity is clear. |
| 5.5 · Time and corrections | Record when an event happened, when Friday learned it and when a fact was valid. Mark superseded facts historical. Prefer explicit corrections and ask about unresolved conflicts. |
| 5.6 · Summaries | Build daily, weekly, monthly and yearly summaries incrementally. Link each to supporting records so Friday can check details and rebuild affected summaries after a change. |
| 5.7 · Ranking | Merge and deduplicate candidates. Rank by relevance, relationship, applicable time, importance and trust. A recent unrelated chat should never displace an older directly relevant fact solely because of age. |
| 5.8 · User controls | Let the user inspect sources, confirm, edit, forget and exclude information. Explain what remains in original chats. Invalidate affected summaries, indexes, caches and checkpoints, and prevent deleted facts from being extracted again from retained sources. |
| 5.9 · Evaluation | Measure retrieval quality, latency and cloud usage over simulated daily use. Compare each new search method with the simpler indexed baseline. |

**Privacy applies from the first step.** Make automatic extraction and cloud processing explicit choices. Sending text for embedding or summarization also counts as cloud processing. Filter by scope, trust and sharing permissions before disclosure, including on fallback. Use local lookups or explain limitations when cloud processing is unavailable. Changing inference providers should leave the user's history intact.

For each record, store its source, creation and event times, validity period, related entities, confidence, importance, trust and confirmation status, sharing policy and last access where useful. Keep the profile small and include only relevant fields. Maintain a distinction between factual corrections, which can preserve history, and deletion requests, which must remove the forgotten information from future recall.

## How we will know it works

- **Phase IV** should pass multi-turn tests for a title-only capture, a missing deadline, conflicting task names, a link that interrupts a request and an explicit correction after context compression. Interrupt a mixed-success website search, restart the server and resume with a compatible provider. Verify that valid results survive and no uncertain action is repeated.
- **Phase V** should use synthetic histories spanning two weeks, six months and one year. Include repeated names, paraphrases, changing preferences, deleted facts, unrelated projects and questions with no recorded answer. Test a provider switch and an embedding outage. Verify the evidence retrieved as well as the final answer.
- **Measure cost and quality together.** Record correct evidence among the top results, answer accuracy, stale or unauthorized disclosures, correct abstentions, median and 95th-percentile search latency, input tokens and provider calls per request. Treat unauthorized disclosure and resurfacing deleted memories as failures.
- **Tune against measurements.** Start experiments with 30–50 candidates and 5–10 useful memories at most when relevant, subject to the prompt budget. Return zero if nothing qualifies. These are starting values. Evaluate an approximate vector index such as HNSW if measured latency warrants the trade-off in recall.

## Design references

[Omi’s conversation and memory tools](https://github.com/BasedHardware/omi/blob/main/mcp/README.md) and the [Limitless lifelog API](https://www.limitless.ai/developers/docs/api) illustrate distinct records and time-based lookup. [LightMem-Ego](https://arxiv.org/abs/2607.11487) explores routing across time horizons. [Graphiti](https://github.com/getzep/graphiti) illustrates time-aware relationships and hybrid search. [LongMemEval](https://arxiv.org/abs/2410.10813) informs the multi-session, temporal, correction and abstention tests. These are references for design and evaluation, with no new dependency selected.
