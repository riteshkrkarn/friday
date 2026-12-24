# Friday testing and improvements log

This is the running record of issues and decisions from everyday testing. The [manual checklist](MANUAL_TESTING.md) has examples to try. Implementation is on hold until testing is finished.

Keep each ID stable. Add dated observations to the relevant entry and give each new issue or improvement the next unused ID. Record what happened, what was expected and any decisions still open.

## FR-01 · Follow-ups create duplicate tasks

**Bug · Open · 2026-12-23**

Friday saved three tasks and asked for the missing Cognito deadline. The answer was “Cognito also needs to be done by this Sunday.” Friday created all three tasks again.

| Task | Original | Second copy |
| --- | --- | --- |
| ATC paper | Dec 26 | Dec 26 |
| Complete MetricAI Node SDK setup | Dec 27 | Dec 27 |
| Migrate MetricAI authentication to Cognito | No deadline | Dec 27 |

The saved records and tool history confirmed three separate additions on the follow-up. The original Cognito task still had no deadline. Friday’s duplicate protection covers a single request and its retries. A new message gets a new request ID.

**Expected behavior.** Update the existing Cognito deadline to Dec 27 and leave ATC and Node SDK untouched. The list should still contain three tasks. Recognize refinements to existing work across messages and chats. If more than one task could match, ask which one before changing anything.

**2026-12-23 · Repeated during the ATC schedule revision**

After the user approved the revised exam-week plan, Friday read all 12 existing records twice, then added nine records across the run without updating any existing ones. The five ATC modules were new. The other four additions overlapped with the existing Node SDK integration task, ATC paper, Node SDK completion and Cognito production work. Today ended up with 21 open records. The old Saturday Node SDK task remained even though the revised plan moved that work to Sunday.

Check the saved list against the approved plan before reporting completion. If duplicate records make the intended target unclear, flag them for review. Do not silently remove tasks or add another copy.

## FR-02 · Parent goals and subtasks

**Improvement · Open · 2026-12-23**

When the user broke down the week, Friday added six independent tasks. The list grew to 12 rows, including the duplicates from FR-01. The breakdown lost its connection to the original goals.

**Confirmed decision.** Keep Cognito migration and Node SDK setup as expandable parent tasks. Preserve their deadlines and reflect progress automatically as subtasks are completed. A later breakdown should refine the existing goal and add only genuinely new work.

Support monthly goals containing weekly goals, weekly goals containing daily goals, and several actionable tasks under each daily goal. A user might group two or three actions under one daily goal.

## FR-03 · Show only the day’s actionable work in Today

**Improvement · Open · 2026-12-23**

Today should show what the user needs to do that day. Keep the broader goals available for review without counting them again as daily work.

The original plan had seven actions for Dec 23–27, 2026. The later exam-week revision below supersedes this example.

| Day | Actions in Today |
| --- | --- |
| Wed, Dec 23 | Get ECS and Cognito permissions from the founder, then complete Cognito staging setup. |
| Thu, Dec 24 | Set up Vertex AI, Bedrock and Azure in the Node SDK. |
| Fri, Dec 25 | Reserve the full day for ATC paper preparation. |
| Sat, Dec 26 | Finish the remaining Node SDK work and meet the ATC paper deadline. |
| Sun, Dec 27 | Deploy Cognito to production. |

The original plan illustrates that a work date can be earlier than the parent deadline.

**2026-12-23 · Revised plan approved in Friday Chat**

| Day | Expected work |
| --- | --- |
| Wed, Dec 23 | Get permissions from the founder, set up Cognito staging once unblocked, and study ATC Module 1. |
| Thu, Dec 24 | Set up Vertex AI, Bedrock and Azure in the Node SDK and study ATC Modules 2 and 3. |
| Fri, Dec 25 | Study ATC Modules 4 and 5 and review weak areas. |
| Sat, Dec 26 | ATC exam only. Keep the rest of the day clear. |
| Sun, Dec 27 | Finish the remaining Node SDK work and deploy Cognito to production. |

## FR-04 · Remind the user about unfinished parent goals

**Improvement · Open · 2026-12-23**

Morning briefs and reminders should flag incomplete daily, weekly and monthly goals as their deadlines approach. Include the time remaining, progress and unfinished work, even when the next subtask is scheduled for another day. Stop warning once the goal is complete.

**Example with two days left in the week**

> Your weekly Cognito migration goal is due in 2 days. You’ve finished 2 of 3 tasks. Permissions and staging are complete. Deployment to production is still pending.

Two days is the confirmed example. The full reminder schedule for each goal period is still open.

## FR-05 · Recognize task dependencies

**Improvement · Open · 2026-12-23**

Friday should understand prerequisites expressed in conversation, even when both tasks are due on the same day.

> I can’t set up Cognito for staging until I get the permissions from my founder.

Getting ECS and Cognito permissions is the first actionable task. Until the founder grants access, Friday should explain what’s blocking staging and avoid recommending it as the next action. Asking for permission alone doesn’t unblock the work.

Once the user confirms access, Friday should recognize that the existing staging task is ready to start. It should stay open until the setup itself is complete.

## FR-06 · Offer manual and automatic model selection

**Improvement · Open · 2026-12-23**

Give the user two ways to select a model. In **Manual**, the user picks a specific model by name. In **Automatic**, the user picks a priority and Friday chooses an available model that can handle the request.

| Suggested label | How Friday should choose |
| --- | --- |
| Fast | Choose the fastest suitable model. |
| Balanced | Allow more time for better understanding and answer quality while keeping response time reasonable. |
| Best | Choose the most capable model for the task, even if the response takes longer. |

For example, selecting **Fast** should be enough to start chatting without having to choose a provider or model. The final labels and how Friday ranks available models are still open.

**2026-12-23 · Show the model used for each reply**

Each reply should show the name of the model that generated it, including when the user selects **Fast**, **Balanced** or **Best**. If a fallback model answers, show that model’s name. Keep the name with the reply so changing modes or reopening the chat leaves earlier replies accurately labeled.

**2026-12-23 · Show elapsed time and token usage beside the model**

Show the time from sending the request to receiving the complete reply and the total tokens used for that reply alongside the actual model name. Make these figures visible without hovering and keep them in chat history. Show the input and output breakdown when available. If usage is unavailable, say so instead of showing zero.

The current interface can show elapsed time beside the model name and token counts on hover or keyboard focus when the reply includes those figures.

**Proposed display with sample values**

> GPT-OSS 120B · 4.2 seconds · 1,248 tokens (900 input, 348 output)

**2026-12-23 · Check whether a manual model choice survives a reload**

After the user selected Groq GPT-OSS 20B, the Friday tab we checked showed NVIDIA Nemotron 3.5 Super VL 120B. The local records contained no completed Groq calls. The picker keeps the selection in memory, so a reload can restore the default. We could not confirm what happened in this session.

Compare the model shown in the picker with the model that answers a fresh Chat message before and after a reload. For example, “Hi” took 1.91 seconds on NVIDIA. Repeat that prompt in a new chat to get a comparable Groq sample.

**2026-12-23 · Groq selection confirmed on the next two requests**

Both requests went to `groq/openai/gpt-oss-20b`. The completed capabilities reply took 1.25 seconds for 515 output tokens. A similar NVIDIA Nemotron 3.5 Super VL 120B reply took 11.86 seconds for 884 output tokens. This is one comparison with different prompts and lengths. The second Groq request failed during a web lookup run (FR-17). Selection after a reload is still unverified.

The picker also logged “Failed to load” just before the successful chat. Its preload check sends this Groq model ID to local Ollama. Skip that check for cloud models and distinguish preload warnings from failed chat requests.

## FR-07 · Work with documents in Chat

**Improvement · Open · 2026-12-23**

The user needs to work with PDFs, PowerPoint slides and Word documents for studying, résumé reviews, portfolio work and job applications.

**Current behavior.** The uploader under **Tools → Data Sources → Sources → Upload / Paste** indexes text for the knowledge base. The picker lists TXT, Markdown, CSV, PDF and DOCX. There is no direct attachment control in Chat.

**Local check on 2026-12-23.** In an isolated check of the upload handler in the project environment, TXT, Markdown and CSV passed. PDF and DOCX hit missing readers. PPT, PPTX and older DOC files were rejected as unsupported. No files were added to the live knowledge base.

**Use cases to support**

- Attach lecture slides and a PDF to a conversation and ask Friday to explain a topic or quiz the user.
- Compare a résumé with a job description and identify relevant experience missing from the résumé.
- Use project documents to draft a portfolio entry grounded in the supplied material.

**Open question.** Should files attached to a chat stay in that conversation by default or also be available for future searches?

## FR-08 · Fix failed task lookups during plan revisions

**Bug · Open · 2026-12-23**

In the approved ATC schedule update, steps 9–11 attempted to find “ATC paper”, “Cognito” and “Node SDK”. The Today tool (`item_store`) describes search but rejects `action=search`. It supports `action=list` with a `query` filter. All three attempts were rejected before execution. They were read operations. No module saves failed.

Use the supported lookup and reconcile matches with the approved changes before adding anything. The same run also reproduced FR-01.

## FR-09 · Explain tool failures and report the actual outcome

**Improvement · Open · 2026-12-23**

The expanded error showed only “Today items” and “The tool reported a problem.” The pasted count of 9 successful steps out of 12 matches the first 12 attempts. The full run had 17 attempts, including 5 successful reads, 9 additions and 3 rejected searches. A successful addition can still be a duplicate.

Name the tool in plain language, identify the attempted action and relevant task, explain the failure, and distinguish saved changes from unresolved work. Keep private arguments and raw errors out of the display. Make interim progress distinguishable from the final result.

> **Today · Find “ATC paper” failed.** Friday used an unsupported search command. This lookup changed nothing. The five study modules were saved. The Saturday Node SDK task still needs review.

**2026-12-23 · Deep Research error reporting**

The research reply and the notification both repeated a raw HTTP exception and a generic documentation link. Show a single readable explanation of which stage failed, what was completed, and whether there is a safe next action. Keep technical details available for diagnosis without exposing credentials or private content. See FR-14 and FR-16.

## FR-10 · Remove the Quick Capture form from Today

**Improvement · Open · 2026-12-23**

“What do you want to track?” is an item creation form with a type, date and Save button. The user adds tasks through Chat and mistook this field for search. Free up the top of Today for priorities. Keep **Search items** for filtering saved records.

## FR-11 · Explain suggestions and what a routine will remind me about

**Improvement · Open · 2026-12-23**

The 9 AM proposal appeared after three task saves in a single request. The creation times point to ATC paper, Node SDK completion and Cognito migration. The rule keeps a count and dates without task IDs. The number stayed at three even as the list reached 21 open items.

Show the triggering tasks and explain what accepting will schedule, including frequency, time and scope. The existing reminder asks the user to review tasks generally. The “save task items” label describes the behavior that triggered the suggestion. It does not describe the reminder.

Keep **Learned rules** for reviewing, changing, accepting, dismissing and stopping routines. Make **Review routine** show useful evidence and a reminder preview. Consider whether a single batch of saves provides enough evidence of a recurring habit.

Deadline suggestions should explain why an item matters now. Account for dependencies from FR-05 so the permissions request takes priority over blocked Cognito setup.

## FR-12 · Keep the morning brief short

**Improvement · Open · 2026-12-23**

The brief listed three deadlines for today and then repeated them in the full list of 21 open tasks. A month of planned work should still produce a short morning summary.

Lead with today’s count, priorities and blockers. Keep the checklist limited to today’s actions under **Tracked items**. Mention important upcoming weekly or monthly deadlines briefly, including unfinished parent goals from FR-04. Avoid repeating the checklist in the summary.

> **Three tasks today.** Ask your founder for ECS and Cognito access first. Study ATC Module 1 while you wait, then set up staging once access arrives. Your ATC exam is Saturday. Node SDK and Cognito production are due Sunday.

## FR-13 · Remove the Planned section from Today

**Improvement · Confirmed for later · 2026-12-23**

The user confirmed removal of the static Planned panel from Today after testing. Keep Schedule Generation, Local-First Finance, Achievement Prompts, and Career & Workload on the roadmap for later. The decision applies only to the panel.

## FR-14 · Deep Research fails with NVIDIA HTTP 400

**Bug · Open · 2026-12-23**

Deep Research returned HTTP 400 from NVIDIA’s chat completions endpoint on a request to find project ideas backed by public forum posts. No research answer was shown.

An offline check with synthetic input confirmed that the research planner passes `num_ctx=16384` through to the NVIDIA request. Check provider compatibility for that option. The request was intercepted before transmission. The original provider response body is unavailable, so the exact cause of the rejection remains unconfirmed.

Verify that the configured model can plan a search and produce a cited answer with supported parameters. When the provider rejects a request, retain a safe diagnostic reason and distinguish that failure from an empty search.

## FR-15 · Match the research mode to the requested sources

**Improvement · Confirmed for later · 2026-12-23**

The user expected Deep Research to search public discussions. The current research mode searches the personal knowledge base. Regular Chat has a separate public web search tool. Resolving the NVIDIA error alone would leave this gap.

**2026-12-23 · Automatic selection and manual override**

By default, Friday should choose one of three research modes from the user’s question. The user can also pick any mode manually. A manual choice takes precedence over automatic selection.

| Mode | Sources | Example request |
| --- | --- | --- |
| Web Research | Public websites, forums, articles and repositories | “What problems do students report on public forums?” |
| Personal Research | Uploaded documents and authorized connected sources | “What did I write in my ATC notes about Module 1?” |
| Combined Research | Public sources and authorized personal material | “Compare my résumé with requirements in current public job postings.” |

Show which mode Friday used. Respect existing permissions in every mode. If the selected sources cannot answer the question, explain the limitation and ask before widening the search. Keep private content out of public search queries.

**Example to test.** Find a real problem worth solving for 10–20 users with TypeScript, MERN and Python. Cite the original user requests, compare existing solutions and identify a specific gap that a small pilot could validate.

## FR-16 · Keep retries tied to the failed request

**Bug · Open · 2026-12-23**

The user saw **Retry request** below a Deep Research failure. Deep Research skips creating a retry record. The button uses a pending regular Chat request from the conversation, which may be an earlier task operation. No retry was executed during investigation.

Test with an unresolved task update followed by a failed research request in the same chat. Any retry shown for research must identify and rerun only that research request in its original mode. If research retry is unavailable, keep the earlier action separate and clearly labeled.

## FR-17 · Preserve useful results when a follow-up web search fails

**Bug · Open · 2026-12-23**

At 4:00:48 PM, regular Chat on Groq GPT-OSS 20B received a question about a reported OpenAI agent experiment. The first web search saved five results. A rephrased search requesting up to ten results failed after about five seconds. Friday ended the request after 12.6 seconds with raw excerpts, a generic error and a warning about duplicate actions. Both steps were read-only. Deep Research was off.

The second lookup reached the search tool. For this kind of text query, the final search fallback uses DDGS. The agent then reported an exception before it could finish the answer. Friday retained the failed query and status but no underlying exception in the saved history. An offline check verified that ten results are allowed and that a timeout and a no-results exception can produce the same failure status. The exact search error and the reason the agent stopped remain unconfirmed.

Keep a safe reason for each failed lookup and for any later failure while writing the response (FR-09). When some sources are usable, give a qualified answer with working links and explain what remains unverified. If the evidence is insufficient, say what is missing. Offer to retry the failed lookup using the saved findings. Skip warnings about duplicate changes for read-only work.

## FR-18 · Remember my background across chats

**Improvement · Open · 2026-12-23**

Maintain one persistent personal profile across conversations and model changes. Learn details the user shares in ordinary interactions so they can continue work without reintroducing themselves. Include their name, roles, skills, projects, responsibilities, career goals, education, coursework, exams, study progress and preferences. Keep useful details from individual conversations linked to the relevant project or subject.

**Example to test.** After discussing MERN, TypeScript, Python, MetricAI and the ATC exam in different chats, ask “What can I realistically finish today?” in a new chat. Friday should use the current exam schedule, project deadlines and blockers without asking for the background again. A later résumé request should draw on professional experience and leave out unrelated exam details.

**Current state.** Friday has a local personal memory database. At the time of this check it contained no saved memories. Capture, recall and sharing with cloud models default to off and had no saved opt-ins.

**Suggested controls.** Let the user review, correct or forget details and see where each came from. Apply corrections across chats, distinguish current facts from past events, and ask when information conflicts. Keep local storage and sharing relevant details with a cloud model separately controllable.
