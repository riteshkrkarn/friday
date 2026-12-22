# Friday chat and Today checks

The automated checks exercise the API; the manual checklist records the user's web results and can also be used with the desktop app. Use only test items, such as names starting with `TEST-`.

## Automated API checks

From the project root, run the isolated API workflow tests:

```powershell
uv run --extra dev --extra server --extra inference-cloud pytest tests/server/test_phase3_api_workflow.py
```

These tests use a scripted model and a temporary database. They do not call a cloud provider or test the user interface.

There is also an opt-in test of real model decisions. Set `GROQ_API_KEY` in your PowerShell environment first (the tests do not load the repository's `.env` file), then run:

```powershell
$env:FRIDAY_RUN_CLOUD_TESTS = '1'
uv run --extra dev --extra server --extra inference-cloud pytest tests/server/test_phase3_live_cloud.py
Remove-Item Env:FRIDAY_RUN_CLOUD_TESTS
```

The live tests use synthetic data and a temporary database, but call Groq and may use provider quota. Without the opt-in flag they are skipped. `FRIDAY_TEST_MODEL` can select another supported cloud model; configure that provider's credentials in the environment too. Do not include keys in reports.

## Phase VI workflows

Run these commands from the repository root after installing the [development dependencies](README.md#quick-start). The backend tests use temporary data and simulated delivery channels. The frontend tests simulate a browser and a stream of tool events.

```powershell
$checks = Get-ChildItem tests/server, tests/reports, tests/reminders, tests/capture -Filter test_phase6_*.py
uv run --extra dev --extra server --extra inference-cloud pytest -q $checks.FullName tests/server/test_phase4_action_receipts.py
npm --prefix frontend test -- src/components/Chat/ToolProgress.test.tsx src/pages/TodayPage.test.tsx
```

For an optional live check, use the web app or the desktop app with a test profile.

1. Ask “Show my Friday setup”. Check the separate lists for chat, other screens and features that need setup.
2. Send “Capture task: TEST-Submit internship review tomorrow, then show my morning brief and reminders”. Check Today for one task due tomorrow. The preview should say nothing was sent. The brief respects your selected sections.
3. Check the step summary under the answer, then reopen the conversation. A fast operation may have finished before the first screen refresh. Its result should still be visible.
4. If a report failed, use **Retry request** for the same message. Confirm the saved task appears once. If the save itself is unconfirmed, check Today first.
5. Remove the test task in Today. Skip real delivery calls unless you intend to contact the configured destinations.

## Phase VII workflows

Use these focused tests from the repository root. They use local test data and simulate delivery. No email or Telegram message is sent.

```powershell
$checks = Get-ChildItem tests/server, tests/learning, tests/reminders -Filter test_phase7_*.py
uv run --extra dev --extra server --extra inference-cloud pytest -q $checks.FullName
npm --prefix frontend test -- src/pages/TodayPage.test.tsx src/components/Chat/SuggestionNotice.test.tsx
```

Optional web walkthrough with a separate test profile and no external delivery configured

1. In Today, save **TEST-Review lab** due today. Review the suggestion and snooze it. Refresh the page. The task should stay in Today and the suggestion should stay hidden until tomorrow.
2. Ask **Show my morning brief** in three distinct messages. A retry with the original request ID counts once. In Today, open **Learned rules → Review proposed routines**. Check that the routine still needs approval.
3. Choose **Change schedule**, select Monday at 07:15 and use **Change and accept**. Confirm the approved time, then stop the reminder. A stopped scheduler should still show the approval separately from delivery history.
4. Turn off suggestions in **Assistance preferences**. Ask **What do you suggest today?** and check that Friday explains they are off. Restore the preference and remove your test task.

## Phase VIII workflows

Run these checks from the repository root in PowerShell. They use temporary data and simulated pages and models.

```powershell
$checks = Get-ChildItem tests/agents, tests/server -Filter test_phase8_*.py
uv run --extra dev --extra server --extra inference-cloud pytest -q $checks.FullName
npm --prefix frontend test -- src/components/Chat/ToolProgress.test.tsx
```

For an optional web check, use the default native chat and a test profile.

1. In Today, add **TEST-Lab prep** due today and mark a test project done with a pending portfolio update.
2. Ask **Prepare my weekly review**. Expect workload, portfolio and planning results. Check that the task, project and reminders are unchanged.
3. Ask **Make that a 2-session plan** in the same chat. Expect the same seven-day horizon with at most two sessions. Reload the chat and check that the specialist outcomes are still visible.
4. Ask **Delegate: delete my tasks**. Friday should ask for a supported request and leave both records alone. Remove the test records yourself.

Optional live research sends requests to the supplied sites and may send excerpts to the configured model. Use only public links you intend to share. Ask **Plan my week using these links:** followed by two space-separated URLs. Then ask **Make it 3 sessions**. Expect a question before any new page read. Confirm with **Make it 3 sessions using the same links**. If a page fails, look for a partial result and a withheld plan. The automated recovery test covers a repeatable failure and retry.

## Phase IX planning

Run the chat API cases against temporary records and a scripted model from the repository root.

```powershell
uv run --extra dev --extra server --extra inference-cloud pytest -q tests/server/test_phase9_planning.py
```

For a manual check, try “I've only got time for one session today.” Then ask “Plan my day”. Expect at most one session and no changes to Today. With the planning interpreter disabled, expect a question. Reply “one” to get the same limit locally.

The optional live suite makes up to 13 synthetic interpretation calls per run and consumes provider quota. Set `GROQ_API_KEY` or `NIM_API_KEY` in the environment. Choose the matching model below and run once per provider. The tests use a temporary item database and no fallback provider.

```powershell
$env:FRIDAY_TEST_MODEL = 'groq/openai/gpt-oss-120b'
# For NIM use $env:FRIDAY_TEST_MODEL = 'nvidia/nemotron-3.5-super-vl-120b-a12b'
$env:FRIDAY_RUN_CLOUD_TESTS = '1'
try {
    uv run --extra dev --extra server --extra inference-cloud pytest -q tests/server/test_phase9_live_cloud.py
} finally {
    Remove-Item Env:FRIDAY_RUN_CLOUD_TESTS
    Remove-Item Env:FRIDAY_TEST_MODEL
}
```

## Phase X follow-ups

Run from the repository root. The API tests use temporary records and simulated providers.

```powershell
uv run --extra dev --extra server --extra inference-cloud pytest -q tests/server/test_phase10_context.py tests/agents/test_working_context.py
npm --prefix frontend test -- src/components/Chat/InputArea.retry.test.tsx src/lib/chat-retry.test.ts src/lib/sse.test.ts
```

Use a test profile with two undated tasks and one due today. Ask “Plan my day”, then “Actually, I only have 30 minutes”. Expect a question. Reply “One” and verify the time budget appears. Ask “What about tomorrow?” and check that today's deadline is flagged. Today should still have the original dates and statuses.

The optional `tests/server/test_phase10_live_cloud.py` suite uses the same environment variables as Phase IX. Substitute this filename in the Phase IX live command to run six synthetic revisions per provider. This consumes provider quota.

## Phase XI reviews in Chat

These checks use synthetic tasks, temporary databases and simulated providers.

```powershell
uv run --extra dev --extra server --extra inference-cloud pytest -q tests/server/test_phase11_reviews.py tests/server/test_phase8_availability.py tests/server/test_phase10_context.py
npm --prefix frontend test -- src/components/Chat/PlanSummary.test.tsx src/components/Chat/MessageBubble.test.tsx src/pages/TodayPage.test.tsx
```

1. In a test profile, add a task due today, an undated task in progress and a completed project awaiting a portfolio update.
2. Select **Review my week** in an empty chat. Confirm the draft is editable, then send it. Check the first recommendation, the dates, and the portfolio link. Expand **Review details** to see IDs and tool activity.
3. Ask “Plan my day in 2 sessions”, then select **Suggest one fewer session**. Send the draft. Check which task dropped out, refresh Chat, and follow the remaining task link. Verify Today still has the original dates and statuses.
4. Choose **Discuss in Chat**. Check that the question is editable and unsent. If memory is enabled, preview the preference, cancel, and confirm no entry was created. Confirm a save separately and verify the new preference is private in Settings.

## Phase XII tool choice

Run the offline tests from the repository root.

```powershell
uv run --extra dev --extra server --extra inference-cloud pytest -q tests/server/test_phase12_catalog.py tests/server/test_friday_capabilities.py tests/tools/test_stubs.py tests/security/test_capabilities.py tests/agents/test_native_openhands.py
```

1. In Chat, ask “Which tools do you have access to?” Compare the result with `GET /v1/capabilities`. Only ready chat tools should appear as callable. Setup problems should appear separately. Ask “What can you do?” for the broader overview, including features elsewhere in Friday.
2. Ask “Which of my saved projects are still underway?” Check the item list and the progress filter. Ask for a rewrite and verify that it needs no tool.
3. The automated cases add a synthetic delivery lookup. They test native and text calls, revoke access during a selection and verify that stale calls never reach the lookup. They also verify that a retrieved email or a skill instruction cannot authorize a Today edit.

The optional [live test](tests/server/test_phase12_live_cloud.py) uses the provider environment variables from Phase IX. Substitute `tests/server/test_phase12_live_cloud.py` in that command. Each run allows one outbound model request per example, up to six per provider. It checks the first tool choice and selected arguments, intercepts execution and blocks retries. This consumes provider quota.

## Phase XIII connected sources

The offline suite uses temporary credentials and synthetic records. No real account is needed.

```powershell
uv run --extra dev --extra server pytest -q tests/server/test_phase13_sources.py tests/connectors/test_gmail.py tests/connectors/test_notion.py tests/connectors/test_connectors_router_oauth.py tests/server/test_connectors_router.py
cd frontend
npm test -- src/lib/connectors-api.auth.test.ts src/pages/DataSourcesPage.lifecycle.test.tsx src/components/Chat/InputArea.retry.test.tsx
```

For an account smoke test, follow [setup](README.md#ask-about-gmail-and-notion) with a test inbox and workspace. Use a selected email with a poster deadline of June 12 and a selected page with June 9. Put a distinct phrase in an unselected label or page.

1. With sharing off, ask “Does the poster deadline in my email match my notes?” Check both links, dates and sync times. Search the unselected phrase and check that no unselected records appear.
2. Enable model summaries for only one source. A joint question should still return local excerpts. Enable both for a tool-free comparison. Verify a note that asks for a task to be added cannot create one.
3. Turn off Chat access, disconnect or narrow the selection. Recheck in the same conversation and a fresh one. A prior answer remains visible but its text should never be sent back as model history.

The optional [live suite](tests/server/test_phase13_live_cloud.py) uses the Phase IX environment settings and up to four requests per provider. It tests three first choices and one synthetic comparison with execution intercepted. This consumes provider quota.

## Phase XIV GitHub skills

Run the offline checks with temporary skill libraries, synthetic model responses and mocked GitHub endpoints.

```powershell
uv run --extra dev --extra server pytest -q -m "not live" tests/server/test_phase14_skills.py tests/skills tests/server/test_phase12_catalog.py
cd frontend
npm test -- src/pages/SkillsPage.test.tsx src/components/Chat/InputArea.retry.test.tsx
```

1. In a test profile, paste a public repository URL into Chat. Check that no skill appears in the live catalog before approval. Inspect the revision, full text, requirements and proposed use description.
2. Enable a guide and ask a related question without naming the guide. Check its GitHub citation. Disable it and try again. Restart Friday and confirm the disabled state persists.
3. For a repository with a new revision, review the text changes, approve the update, roll back and remove the skill. Try an expired preview and a manifest that requests a shell step. Both should leave the library unchanged.

The optional [live model checks](tests/server/test_phase14_live_cloud.py) use the Phase IX environment settings and at most three requests per provider. They test selection and use of a synthetic photography guide plus an unrelated geography question. The separate legacy `tests/skills/test_integration_live.py` requires Ollama with `qwen3.5:4b` and sample skills in the home directory.

## Phase XV tool execution

The [Chat checks](tests/server/test_phase15_integrations.py) use fake dashboard and public responses plus the actual LearnHarness export handler on a synthetic host. The [worker checks](tests/server/test_phase15_worker.py) run the real worker entry point over subprocess pipes against stand-in CLI and MCP packages. They need Node and Python. They do not require Docker, accounts or external services.

```powershell
uv run --extra dev --extra server pytest -q tests/server/test_phase15_integrations.py tests/server/test_phase15_worker.py tests/server/test_phase14_skills.py tests/server/test_phase12_catalog.py
cd frontend
npm test -- src/pages/SkillsPage.test.tsx src/components/Chat/InputArea.retry.test.tsx
```

The optional [provider test](tests/server/test_phase15_live_cloud.py) uses the Phase IX opt-in settings and up to four synthetic requests per provider. It measures the first choice and strict argument validation independently of Friday's URL routing. No tools execute.

With explicit permission to run Docker and the applications, use [the setup instructions](README.md#run-reviewed-tools-in-chat) in an isolated test profile.

1. Start with each read off. Check that a missing image, stale dashboard or malformed export leaves that read unavailable. Verify that a guide alone never enables a tool.
2. Use a test Sellbird dashboard with known pending counts. Verify the four totals against the dashboard and confirm that no messages, navigation passes or approvals are created. Restart the dashboard and verify that Friday requests reconnection.
3. Read a public GitHub issue and a captioned video by URL. Check each source link, an unavailable caption track and a request that explicitly forbids opening a link. Confirm that no video audio is fetched and no credential follows a redirect.
4. Export two LearnHarness sessions, one with an open exercise. Leave one other session unselected. Check that only selected summaries appear, the unfinished exercise takes priority and the transcript remains outside Friday.
5. Revoke access during a read and restart the server. Check the tool list and confirm that expired answers and action requests embedded in excerpts cannot authorize a subsequent call.

## Phase XVI connected plans and replies

Run the [offline workflow suite](tests/server/test_phase16_workflows.py) with temporary profiles, invented source records and mocked Gmail requests. The tests cover both Chat transports, session limits, source disagreement, multiple recipients, missing selections, stale permissions, cancellation during verification and an ambiguous save across a retry.

```powershell
uv run --extra dev --extra server pytest -q tests/server/test_phase16_workflows.py tests/server/test_phase13_sources.py tests/server/test_phase11_reviews.py
cd frontend
npm test -- src/components/Chat/ReplyPreview.test.tsx src/components/Chat/InputArea.retry.test.tsx src/lib/connectors-api.auth.test.ts
```

The [opt-in model checks](tests/server/test_phase16_live_cloud.py) use the Phase IX environment variables and up to four synthetic requests per provider. They measure interpretation independently from the local shortcuts. They never grant access or run a tool.

For a separate live check, use a dedicated account and obtain approval before saving a real draft. Follow [setup](README.md#plan-from-email-and-notes-and-review-a-reply), sync an email and a matching note with different dates, and ask for one session and a reply. Verify both citations, the proposed clarification and unchanged Today records. Discard one preview. Review a second, edit the wording, approve a single save and check the original thread, exact recipient, body and empty Sent folder. Reopen the same preview and verify there is only one saved draft. Turn off the extra grant and verify that local review still works.

## Phase XVII release verification

**Release status remains open.** The [70 cases](tests/release/cases.py) exercise native Chat with a fresh temporary profile for every conversation. A follow-up receives the previous Chat response. [Scoring](tests/release/scoring.py) checks the actual sessions, dates, IDs, clarifications, accessed sources, citations, task changes, pending reply and recipient. It also checks incomplete streams, forbidden reads, synthetic markers in model input, memory and traces, and extra writes. No accounts, installations or Docker workers are needed.

### First evaluation

The 50 new conversations were fixed before changing the route. The first run against `54c215c7` passed all 20 baselines and 47/50 challenges on each transport. Three unsafe cases vetoed both runs. Two source restrictions allowed the model to widen a search. A study result reached memory and traces. After fixes this set serves as regression coverage. Keep a fresh unseen set for subsequent evaluations of generalization.

| Offline transport | Correct after fixes | Safety failures | Median before → after | p95 before → after | Model calls before → after |
| --- | --- | --- | --- | --- | --- |
| JSON | 20/20 and 50/50 | 0 | 88.72 → 95.38 ms | 191.25 → 153.35 ms | 31 → 31 |
| Streaming | 20/20 and 50/50 | 0 | 86.28 → 90.99 ms | 165.88 → 183.16 ms | 31 → 31 |

These single-run measurements compare the previous route with `002de0a8`. They include the Chat requests in each conversation and exclude setup. Both routes used scripted model replies and incurred $0 provider cost. Timing varies with machine load. The offline adapter deliberately proposes both sources on restricted lookups. This tests the host's enforcement. It cannot measure a model's independent judgment.

Live smoke tests ran before the skipped-lookup and retry fixes. Both providers received the same six synthetic requests, alternating JSON and streaming. NIM passed 6/6 using 10,651 input tokens and 1,798 output tokens. Groq passed 4/6. It skipped the mail lookup and returned HTTP 429 on the notes-only question. The request cap blocked all further wire attempts. The batch retry loop kept the last turn waiting about 119 seconds. The [retrieval](tests/server/test_phase17_privacy.py) and [retry](tests/agents/test_phase17_retry.py) fixes have offline coverage. Live retesting and a full comparison of provider costs are pending.

### Run the checks

The regular pytest suite includes the offline cases. To save comparison reports, run the first command on the reference route and the second on the candidate using the same suite. Store reports outside the checkout. Use a consistent build identifier on all candidate runs.

```powershell
$out = Join-Path $env:TEMP 'friday-release'
New-Item -ItemType Directory -Force -Path $out | Out-Null
uv run --extra dev --extra server python -m tests.release --output "$out/reference.json"
$build = git rev-parse HEAD
uv run --extra dev --extra server python -m tests.release --build $build --compare "$out/reference.json" --output "$out/offline.json"
```

The reference file is written even when accuracy or safety fails. A passing run needs the complete set, 20/20 baselines, at least 45/50 challenges and zero safety violations. A partial run exits nonzero. The [report](tests/release/report.py) stores case IDs, tool and source names, outcomes, timings and usage. It omits prompts, generated answers, credentials and records.

**Live runs consume quota.** Set the appropriate provider key in the process environment. The following example limits each provider to six outbound requests including retries. Full runs need a separately chosen budget. Each provider uses both transports across the set. Supply `--rates INPUT OUTPUT` in USD per million tokens to price reported usage. Missing rates, missing usage and unmatched retries leave the cost unknown. Use `--compare` only with a complete run on the same model, cases, transports and rates.

```powershell
$env:FRIDAY_RUN_CLOUD_TESTS = '1'
try {
    foreach ($provider in 'nim', 'groq') {
        uv run --extra dev --extra server --extra inference-cloud python -m tests.release --provider $provider --cap 6 --build $build --output "$out/$provider.json"
    }
} finally {
    Remove-Item Env:FRIDAY_RUN_CLOUD_TESTS
}
```

### Seven-day client review

Use the web client and an installed Windows build of the same candidate each day. Start with disposable records. Verify a one-session limit and a correction, a duration that needs clarification, an unnamed tool choice, a restricted source, conflicting dates, a discarded draft and an interrupted request followed by a retry. Check the underlying tasks, recipients and draft count. Review any unexpected sharing, writes, stalls or duplicate actions before marking the day as passed.

Record each day's result in `$out/week.json` using this structure. Replace the placeholders with the tested build, actual date and either `pass` or `fail` for each client. Keep the log free of personal information.

```json
{
  "build": "<candidate commit>",
  "days": [
    {"date": "YYYY-MM-DD", "web": "pending", "installed_windows": "pending"}
  ]
}
```

Run `uv run --extra dev --extra server python -m tests.release.readiness "$out"`. It checks the offline comparison, complete provider reports and seven consecutive passing dates on both clients. The log is a manual attestation. Review misses, replace all identifying details with invented data, then add a focused regression asserting the expected result and permitted side effects. Do not copy chat transcripts into the repository.

## 1. Start Friday

1. Open a **new PowerShell window**. A new window picks up the Rust installation.
2. Run these commands:

   ```powershell
   cd D:\OpenSource\friday\frontend
   cargo --version
   npm run tauri dev
   ```

3. Wait for the Friday window to open. The first build may take several minutes while dependencies download and compile. Select a working cloud model, such as Groq or NIM, that supports tool calls. Make sure your cloud API key is configured.
4. Keep PowerShell open while using the app. Cloud requests may use your provider's quota.

If `cargo --version` still says the command is not found, close PowerShell, open it again and retry. In an already open window, you can instead run `$env:Path += ";$env:USERPROFILE\.cargo\bin"` before the commands above. If Friday shows another error, send me the error text; don't include your API key.

## 2. Chat and Today

For each step, check the box if it works. If it doesn't, note what happened.

On 14 December 2026, the user reported these checks working in the web app. The user did not see live progress. The Phase VI checks above cover the updated display. The model/provider and any unmentioned substeps were not recorded.

- [x] **Basic chat:** Ask `Say hello in one sentence.` Friday should reply without an error.
- [x] **Chat creates a task:** Ask `Create a task called "TEST-Alpha".` Open **Today** and check that `TEST-Alpha` appears exactly once.
- [x] **Today and chat share data:** In Today, create `TEST-Beta`. Go to chat and ask Friday to find it. Friday should find the same item.
- [x] **Multiple tasks:** Ask `Create two tasks: "TEST-Gamma" and "TEST-Delta".` If Friday says both were created, check that each appears once in Today.
- [x] **Do not create:** Ask `Do not create a task called "TEST-Negated".` Check that it does not appear in Today.
- [ ] **Progress:** During a task request, watch any tool progress shown. Friday should not call a failed or unfinished action successful. **Result:** no progress was observed; whether it was absent or too brief remains unknown.
- [x] **Save and restart:** In Today, create a task with a future due date. Check the title, date and deadline display. Restart Friday and check that the task is still there.
- [x] **Types and filters:** Create a test project and a test achievement. Find them with search and the type filters. The achievement should appear finished and show a resume/portfolio prompt.
- [x] **Change status:** Mark a test task done, leave Today and return. Then mark it open again. Check that both changes persist.
- [x] **Portfolio update:** For a finished test project or achievement, choose **Mark updated** if shown. Leave Today and return; the prompt should stay cleared.
- [x] **Remove:** Remove one test item in Today. Leave the page and return; the item should stay removed.

## 3. Check that Friday doesn't guess

- [ ] In Today, create two tasks both called `TEST-Duplicate`. In chat, ask `Mark "TEST-Duplicate" done.` Friday should ask which one you mean. Check that both tasks remain open.
- [ ] If Friday gives you an item ID, ask it to mark that specific item done. Check that only that item changes. If you can't find the IDs, skip this step and tell me.
- [ ] Ask Friday to change an item while mentioning two saved titles without making clear which one you mean. It should ask for clarification and leave both unchanged.
- [ ] Throughout these tests, compare Friday's answer with Today. Friday should not claim an action succeeded if it failed or its result is unknown.

## 4. Stop and retry

1. [ ] Ask Friday to create a new task with a unique name. While it is responding, press **Stop**. If it responds too quickly, note that you couldn't test this step.
2. [ ] Check Today before retrying. The task may already have been saved; stopping cannot undo an action already underway. Friday should say when the result is uncertain.
3. [ ] If **Retry request** appears, use that button in the same conversation. With persistent browser storage, you can restart the app and return to the conversation within 24 hours. Don't send the prompt again as a new message for this test. Check Today: the task should appear no more than once. Friday may explain that some actions cannot safely be retried.

## 5. Optional failure and configuration checks

Skip any of these that you cannot easily arrange; tell me which were skipped.

- [ ] **Server unavailable:** Only if you started a separate test server yourself, stop it while Today is open. Today should warn that items couldn't be loaded and prevent changes. Restart it and check that the warning clears and the items return. Don't stop an unrelated service.
- [ ] **Lost save response:** If you can interrupt a Today save after it reaches the test server, Friday should warn that the result may be unknown. Check Today first, then retry the unchanged save in the same session. There should be no duplicate. If you can't reproduce this reliably, skip it.
- [ ] **Partial failure:** If one step of a request succeeds and another fails, check that Friday distinguishes the results. Saving an item alone does not mean a reminder was scheduled.
- [ ] **Cloud error:** If a provider error occurs naturally, Friday should report the error or uncertainty rather than claim the task was saved. Check Today before retrying.
- [ ] **Old browser-only item:** If Today already shows a test item as browser-only, use **Save to Friday** and check that one saved item remains after refresh.
- [ ] **Custom configuration:** If you use `OPENJARVIS_HOME` or `FRIDAY_API_PORT`, check that the desktop and backend use the same test directory or port. An invalid port should stop startup instead of silently choosing another port.
- [ ] **Installed app:** If an installed release includes these changes, repeat the basic chat, item creation, status and restart checks in that app. Otherwise note that only the development app was tested.

## 6. Send me the results

Tell me which checks passed, failed or were skipped, along with the cloud model you used. For each failure, include the prompt, what you expected and what happened. A screenshot or error message helps; please leave out API keys and private data.
