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
