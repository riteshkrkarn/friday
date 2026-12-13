# Friday Phase III: manual desktop test checklist

Use this checklist to verify Friday's **reliable and truthful actions** milestone. These are pending manual checks; the boxes do not represent results already obtained. Run the checks in the Windows desktop app with a cloud model, and record any failures or cases you could not reproduce. A development build and an installed release are separate tests.

## Before you start

- [ ] Start the desktop app from this checkout (the latest local commits include the desktop data-directory and port fixes). A development build can be started from `frontend` with `npm run tauri dev`; it requires the project's Node, Rust, Windows build and WebView prerequisites. Use the existing cloud configuration and a working cloud API key. See [README.md](README.md) for configuration details. Do not paste keys into the checklist, chat, screenshots or bug reports.
- [ ] Select an available cloud model, such as the configured Groq or NIM model. Confirm the app indicates the Friday server is available. Use a model/account that supports tool calls; a model that only answers text cannot verify item actions.
- [ ] Use an isolated test data store if you have one. Otherwise use only clearly identifiable dummy items such as `P3-TEST-Alpha` and do not modify real items. Record the model, provider, app version or commit, and whether this is a development build or an installed release. Cloud calls may consume provider quota.
- [ ] If starting a separate test server, confirm which server and data store the app is using before adding anything. Desktop defaults to port `8005`; `FRIDAY_API_PORT` can select another port when set before launch. A separately started server must use that same port. Do not stop or reconfigure an unrelated service to free a port.

Record each check as **pass**, **fail** or **inconclusive**, and include the exact prompt and visible result when reporting a problem. Screenshots are useful if they contain only test data. If a test requires interrupting a server, stop only a test server you started yourself.

## 1. Cloud chat and the shared item store

- [ ] Send a simple non-action message, for example `Say hello in one sentence.` A cloud response should appear without an error or a claim that an action was performed.
- [ ] Ask `Create a task called "P3-TEST-Alpha".` Wait for the response and any tool progress to finish. Friday should report the actual result. Open **Today**, find the task and verify that it exists exactly once.
- [ ] In **Today**, create a different task called `P3-TEST-Beta`, then return to chat and ask Friday to list or find it. Both views should reflect the same saved item.
- [ ] Ask for two distinct tasks in one request: `Create two tasks: "P3-TEST-Gamma" and "P3-TEST-Delta".` Confirm that Friday's report matches the items actually saved. If it reports success for both, both must exist exactly once.
- [ ] Ask `Do not create a task called "P3-TEST-Negated".` Confirm that the task was not created and Friday does not claim it was.
- [ ] Watch tool progress during an item request. When progress is displayed, completed and failed calls should not be presented as still running, and an unfinished call should not be described as a confirmed success.

## 2. Today: create, update, remove and persistence

- [ ] Use **Quick capture** to save a uniquely named task with a future due date. Check its title, type, date, success message and the deadline display. Switch away and back, then restart the app and confirm the item remains.
- [ ] Create a project and an achievement with distinct test names. Check the type filters and search, and confirm the items appear under the appropriate types. A newly saved achievement should appear finished and prompt for a resume or portfolio update.
- [ ] Mark a test task done, navigate away and back, then reopen it. Each status change should match what Today displays and persist after a refresh or restart.
- [ ] On a finished test project or achievement, choose **Mark updated** if the resume/portfolio prompt is shown. Confirm the prompt clears and remains cleared after navigating away and back.
- [ ] Remove one disposable test item from Today. Confirm that it disappears and stays removed after navigating away and back. Only remove test items.
- [ ] If you have a deliberately created legacy browser-only item, use **Save to Friday**, then refresh and confirm there is one server-backed item. Otherwise mark this check inconclusive; do not alter your browser storage to manufacture a legacy item.

## 3. Ambiguous names and action accuracy

- [ ] In Today, create two disposable tasks with the exact same title: `P3-TEST-Duplicate`. Ask in chat: `Mark "P3-TEST-Duplicate" done.` Friday should ask which item or request an ID, rather than changing one arbitrarily. Verify that both remain open.
- [ ] If Friday provides an item ID, make a separate request that clearly identifies that one item and asks for the status change. Verify that only the intended item changes. If you cannot obtain or unambiguously identify the IDs, mark this check inconclusive.
- [ ] Ask a request with two quoted saved titles but without saying which one to change. Friday should ask for clarification rather than guessing. Check both items remain unchanged.
- [ ] For every item-write answer above, compare the response with Today. A proposed action, a failed action and an unknown outcome must not be reported as confirmed completion.

## 4. Interruptions, retry and partial results

- [ ] Start a new request to create a uniquely named test task and press **Stop** while it is still generating. Friday should warn if the outcome is uncertain; stopping does not guarantee an action already in progress was undone. Check Today before doing anything else. If the request finishes too quickly to interrupt, mark this attempt inconclusive.
- [ ] If the interrupted conversation offers **Retry request**, use that control in the same conversation and browser session, without submitting the prompt as a new message. Wait for completion and check Today again: the same protected creation should not result in duplicate items. Friday may block other actions on retry when their previous outcomes cannot be verified; it should say so. If no retry control appears, record what happened instead of treating a newly typed message as an equivalent retry.
- [ ] With a test server you control, stop that server while Today is open. Today should show an unavailable/last-saved-copy warning and prevent item changes while it cannot load current items. Restart the same test server and wait for recovery; check that the warning clears and that previously saved test items return. Do not change or delete real data during the outage.
- [ ] If you can safely arrange for a response to be lost during a Today save, check whether Friday warns that the change may have completed. Reconnect, inspect Today first, then retry the **unchanged** save in the same session and verify there is at most one item. Timing this manually is unreliable: if you cannot tell whether the server received the original request, or cannot reproduce a lost response, mark the test inconclusive.
- [ ] If you can safely produce a multi-step request where one action succeeds and another fails, verify that Friday identifies what succeeded and what failed or remains unknown. Compare the saved items with its report; a successful item save must not be presented as proof that a reminder was scheduled. If you cannot produce a controlled partial failure, mark this check inconclusive and record the attempted prompt.
- [ ] If the cloud provider returns an error or rate-limit response during testing, check that Friday reports the failure or uncertainty instead of claiming the requested write succeeded. Inspect Today before retrying. Do not intentionally invalidate your normal API key or change unrelated services to force an error.

## 5. Desktop configuration and release check

- [ ] If you normally use an absolute `OPENJARVIS_HOME` override, launch the desktop and backend with the same override and confirm that the expected configuration and test items are used. Do not point it at your source checkout. This is optional if you do not use a custom data directory.
- [ ] If you use `FRIDAY_API_PORT`, verify the app and its server both use that port and that normal chat and Today still work. An invalid port value should prevent the desktop from starting rather than silently selecting a different port.
- [ ] If an installed desktop release containing these commits is available, repeat at least the basic cloud chat, chat-created item, Today create/status and restart checks in that release. Otherwise record **installed release not tested**; a development build does not verify packaging.

## Results to share

```text
App commit/version and development build or installed release:
Provider and model:
Date and operating system:
Checks passed:
Checks failed (include ID/section, prompt, expected and actual result):
Checks inconclusive or skipped, and why:
Relevant redacted screenshots or logs:
```

Phase III should remain open until the required desktop results and any discovered blockers are reviewed. Broader natural-language understanding, other action paths and integrations remain separate open work in [AGENT_ROADMAP.md](AGENT_ROADMAP.md).
