# Hackathon discovery in Friday

Open **Hackathons** from the sidebar to discover events. Today keeps your daily work, tracked events and reminders. See [discovery controls and API examples](README.md#discover-hackathons).

## 1. Make manual discovery useful

- [x] Fetch paginated [Devpost and Devfolio listings](src/friday/hackathons/sources.py) with `httpx`. Preserve source links, times and time zones. Separate registration, submission and event dates.
- [x] Store listings, source IDs, profiles and an optional item reference separately from `items` in Friday’s active `items.db`. Group identical canonical event URLs across feeds. Keep cached results on failure and show each source’s last successful refresh.
- [x] Evaluate matches on every read using the current profiles and listings. Map “Machine Learning/AI” to “AI”. Explain matches and separate listings with missing information.

Run the [live test](tests/hackathons/test_live.py) in PowerShell by setting `$env:FRIDAY_LIVE_HACKATHONS = '1'` for the test session and running `python -m pytest -q -s tests/hackathons` in Friday’s virtual environment. It refreshes both feeds twice in a temporary database.

## 2. Connect discovery to Today

- [x] Extend [the discovery API](src/friday/server/hackathon_routes.py) with tracking actions. Open [Discover](frontend/src/pages/HackathonDiscovery.tsx) from Today. Default to tracked items. Make **Ignore** reversible and persistent.
- [x] **Interested** creates an open hackathon or links one the user selects. **Joined** marks it in progress. Save the item and link atomically in [the catalog](src/friday/hackathons/catalog.py). Retries reuse the item. Refresh respects edits and deletions.
- [x] Confirm the next due date or leave it blank. On joining, offer to replace registration with submission. Flag date changes for review. Never infer a deadline from event start. Only tracked items enter Friday’s existing [reminder digest](src/friday/reminders/service.py).

## 3. Separate discovery from daily work and automate refreshes

- [x] Move filters, browsing, tracking and Ignore to the dedicated [Hackathons page](frontend/src/pages/HackathonsPage.tsx). Redirect old discovery bookmarks. Keep tracked items, daily review and reminders in Today.
- [x] Offer [daily refresh](src/friday/hackathons/automation.py) while Friday runs, with catch-up on restart. Prevent overlap with manual refreshes. Keep network calls off the reminder loop.
- [x] Make alerts opt-in. After a silent first sync for each source, summarize new confirmed matches once daily on Hackathons. Record alerted event IDs and respect quiet hours and pause settings.
- [x] Let [Chat](src/friday/hackathons/reports.py) read the same matches with source links. Keep public web research separate. Defer MLH, HackerEarth, custom feeds, prize and team filters, and extra reminder intervals until source coverage improves.

## 4. Verify and switch over

- [x] Test duplicate feeds, partial failure, profile edits, missing dates, concurrent saves, joining and deletion. Run Friday’s item, capture, reminder, brief and Today tests.
- [x] Check that one tracked event keeps the same ID in Today, the morning brief and reminder preview. Disable discovery, remove the listing and restart Friday. Confirm the item remains usable. Verify that deleting the item prevents stale requests from recreating it. See [workflow and restart tests](tests/hackathons/test_switchover.py).
- [x] Restart with scheduled discovery enabled in a temporary profile. Verify a silent first refresh, one summary for new matches, and no repeat alert after another restart.
- [x] Compare live listings against event pages on both platforms. Check [Devpost dates](https://spartahack-12.devpost.com/), [hybrid participation](https://developerweek-2027-hackathon.devpost.com/) and [Devfolio dates and location](https://hack-1736.devfolio.co/). Flag unusually short event windows for review.
- [x] Confirm the local HackFind scheduler is inactive and recheck choices. Back up both databases and HackFind's Git history. Recreate the saved filter with fresh listings and verify the existing Friday items against the backup. The local HackFind database contained no interested, joined or ignored events.
- [x] Archive the local HackFind working tree, including its Git history and local settings. Keep the verified backups separately.
- [x] Rebuild Friday with the old folder absent. Run the frontend suite and verify the active filter, Chat, live feeds, tracking and reminders with Python access to both the archive and backups blocked.

Friday fetches Devpost and Devfolio directly and stores filters, choices and listings in its own `items.db`. Discovery, Chat and reminders run independently of the archived project and backups. The migration script is optional and only runs when explicitly invoked.

### Repeating the local migration

The local migration is complete. For another installation, use Friday’s virtual environment from the repository root. The [migration command](scripts/migrate_hackfind.py) reads a standalone copy of the legacy database in read-only mode and fetches both public feeds into memory. Preview first.

```powershell
$legacy = Read-Host 'Path to a copy of hackfind.db'
python scripts/migrate_hackfind.py $legacy
```

If the preview is correct and the legacy server is stopped, append `--apply`. The command backs up HackFind and any existing Friday item database under `backups/hackfind-<UTC timestamp>` in Friday’s data directory. It checks both backups, then publishes the filters and fresh listings in one transaction. A failed feed, unsupported criterion, non-new status or conflicting filter blocks the import. Preserve any choices in Friday before retiring the old installation. See [migration tests](tests/hackathons/test_migration.py).

Keep HackFind stopped while using Friday’s optional daily schedule. Starting the old backend also starts its scheduler. The import leaves alert settings alone. Friday covers Devpost and Devfolio. MLH, HackerEarth and custom source adapters remain outside this migration.

For recovery, keep the backup private. With both applications stopped, restore into a separate directory first and compare any newer items before replacing live data. The Git bundle preserves committed code and history. Keep local environment files separately.
