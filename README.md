<!-- Modified by the Friday project from OpenJarvis. See NOTICE and LICENSE. -->
<div align="center">
  <img alt="Friday" src="assets/Friday_Horizontal_Logo.jpg" width="420">

  <h1>Friday</h1>
  <p><i>A personal AI assistant for conversations, tasks and the tools you use every day.</i></p>

  <p>
    <img src="https://img.shields.io/badge/python-3.11%E2%80%933.13-blue" alt="Python 3.11-3.13">
    <img src="https://img.shields.io/badge/inference-NVIDIA%20NIM%20%2B%20Groq-ff5722" alt="Inference: NVIDIA NIM + Groq">
    <img src="https://img.shields.io/badge/license-Apache%202.0-green" alt="License: Apache 2.0">
  </p>
</div>

---

## Overview

**Friday** is a cloud-first personal assistant for Windows and the web. Ask it to research a link, save a task, or check what is due tomorrow. Chat and **Today** share the same local records for tasks, projects, hackathons and achievements.

Friday runs its backend on your computer and uses cloud models for reasoning. You can use the web app without a local language model, a GPU or the Rust desktop toolchain. The native chat prototype supports multi-step requests, protected retries and opt-in recall from a searchable local history.

[Quick start](#quick-start) · [Technical architecture](#technical-architecture) · [API example](#api-example) · [Storage and memory](#storage-and-memory) · [Roadmap](AGENT_ROADMAP.md)

---

## Quick Start

Use PowerShell from the repository root. The [backend](pyproject.toml) requires Python 3.11–3.13 and the commands below use `uv`. The [frontend](frontend/package.json) requires Node.js 22.22+ and npm 11.19+.

### 1. Configure API keys

Create an untracked `.env` file in the repository root. Set the key for each provider you want to use. The [shipped configuration](configs/friday/config.toml) starts Chat on Groq and uses Cloudflare Workers AI for background work and Groq rate limits. Vaaya, FreeModel and Nabh add fallback capacity for standalone public questions. Sarvam requires manual selection. NVIDIA NIM checks selected complex answers and remains available for other eligible failures.

```env
GROQ_API_KEY=gsk_...
CLOUDFLARE_ACCOUNT_ID=your_account_id
CLOUDFLAREAI_API_KEY=your_workers_ai_token
VAAYA_API_KEY=your_vaaya_key
NABH_API_KEY=your_nabh_key
FREEMODEL_API_KEY=your_freemodel_key
SARVAM_API_KEY=your_sarvam_key
NIM_API_KEY=nvapi-...
```

Friday also accepts `CLOUDFLARE_API_TOKEN`, which takes precedence over `CLOUDFLAREAI_API_KEY`. Omit the Cloudflare credentials to skip Workers AI. Restart the server after changing credentials or the configuration.

### 2. Start the backend

```powershell
$env:FRIDAY_CONFIG = Join-Path (Get-Location) 'configs\friday\config.toml'
uv run --extra server friday serve
```

This selects Friday's checked-in configuration for the current PowerShell session. Omit the environment variable to use your existing Friday configuration instead.
By default, the API server starts on `http://127.0.0.1:8005` with live request and engine telemetry logs. The active configuration or `--port` can override this.

The checked-in configuration allows up to 300 seconds for both streamed and non-streamed agent requests. To adjust the overall deadline, change `agent_stream_timeout_seconds` under `[server]` in your active configuration and restart the backend. The default is 120 seconds. The value must be a positive finite number. Individual tools and providers can have shorter limits.

The desktop app also defaults to port 8005. If that port is occupied, set `FRIDAY_API_PORT` to an unused port between 1 and 65535 before starting the app. Its desktop-managed backend will use the same port. If connecting to a separately started backend, start it on that port as well.

### 3. Start the web app

Open a second PowerShell window in the repository root. Keep the backend running.

```powershell
cd frontend
npm install
npm run dev
```

Open [Friday](http://localhost:5173/) and select **Get started** to enter the app. Bookmark [Chat](http://localhost:5173/chat) to skip the landing page.

If you changed the backend port, set `FRIDAY_VITE_PROXY_TARGET` to its full URL before running `npm run dev`. Run `npm run build` to bundle the homepage and app into `src/friday/server/static/`.

### Optional Google Antigravity research

Install the [official Antigravity CLI](https://antigravity.google/docs/cli/headless/) on the computer running Friday. Run `agy` once, sign in with your personal Google AI Pro account and confirm `agy usage` works. Restart Friday if the CLI was just added to PATH. The desktop app can stay closed. No Gemini API key is needed.

In Chat, select **Antigravity** or type `/agy Find upcoming student hackathons in India`. The long form `/antigravity` works too. Each request uses one headless session. Friday displays the final answer in Chat. Use **Stop** to cancel. Ask a fresh, self-contained question each time.

- Use short public questions only. Friday applies the public question filter (up to 400 ASCII characters, no links or private workflows). The filter cannot detect every sensitive detail.
- Friday sends the question with fixed research instructions. It omits chat history, projects, attachments, private lookups and Friday API keys. Both sides of the exchange stay out of subsequent model requests. The chat is still saved locally and Google's own CLI settings and history apply.
- Friday uses a temporary folder, asks for public search and denies command, file, MCP and direct URL permissions. It runs one request at a time on the local server. Groq stays primary and automatic routing never selects Antigravity.
- In **Model quotas**, select **Check Antigravity** for plan usage and local reset times. This runs `agy usage --json` on demand. Friday disables [AI credit overages](https://antigravity.google/docs/cli/credits/) for research sessions. It never retries or switches providers on failure.

<details>
<summary>Optional voice capture, reminders and Telegram setup</summary>

For Windows voice capture with Deepgram, configure `DEEPGRAM_API_KEY` and start the backend with `uv run --extra server --extra speech-cloud friday serve`. The hotkey defaults to double-tapping Right Ctrl. To use local Whisper instead, start it with `uv run --extra server --extra speech friday serve`. The Today page shows whether the hotkey listener started.

Daily reminders run at 8:00 AM in the computer's local time while the backend is running. If Friday starts later that day, it checks for missed reminders on startup. The time and deadline window can be changed in the active `[reminders]` configuration.

Web reminders need no additional credentials. To also send reminders by email, set `SMTP_HOST`, `SMTP_PORT`, `EMAIL_USERNAME`, and `EMAIL_PASSWORD` in `.env`. For Telegram delivery, set `TELEGRAM_BOT_TOKEN` and `TELEGRAM_CHAT_ID`. To receive `/capture` messages as well, enable the Telegram channel in the active config and restrict it to your chat:

```toml
[channel]
enabled = true
default_channel = "telegram"

[channel.telegram]
allowed_chat_ids = "YOUR_TELEGRAM_CHAT_ID"
```

</details>

### 4. Run tests

From the repository root, run the API and recovery tests with scripted models and temporary databases. Then run the frontend suite.

```powershell
uv run --extra server --extra dev --extra inference-cloud pytest -q tests/server/test_phase3_api_workflow.py tests/server/test_phase4_direct_lookup.py tests/server/test_research_checkpoint.py tests/server/test_phase4_workflow.py
uv run --extra server python -m friday.memory.evaluate
npm --prefix frontend test
```

The [memory evaluation](src/friday/memory/evaluate.py) uses temporary databases and simulated embeddings. For live provider checks, run `uv run --extra server --extra dev pytest tests/engine/test_cloud_endpoints.py -v`. The [agent testing guide](test.md) covers opt-in cloud scenarios and manual web and desktop checks. Live tests use provider quota.

---

## Monitor model usage

Open **Overview → AI usage** or read `GET /v1/telemetry/ai`. Refresh to see completed attempts by model over the last 60 seconds and rolling 24 hours, including retries, fallbacks, failures and rate limits. These are Friday's observations on this device. Other applications can use the same account. The provider's quota window may differ.

Token totals include reported usage only. Cached input is included in input. A tilde marks an approximate request size based on serialized chat messages and tools, including for failed requests. A dash means unknown. A completed agent run means the agent returned without a reported failure or partial result. Answer accuracy requires separate evaluation. Local-only actions produce no model records.

With `[telemetry]` enabled, Friday stores seven days of model metadata beside the telemetry database in `telemetry.ai.db`, pruning older attempts on writes. The latest 20 attempts appear on Overview. The records exclude prompts, replies, tool results and API keys. Set `ai_usage = false` under `[telemetry]` to disable this local history. Resetting telemetry clears it. MetricAI export has its own opt-in and queue.

### Free-tier quotas

Open **Tools → Model quotas** or follow **Model quotas** on Overview. The page reads `GET /v1/quotas` every 15 seconds while visible, even with telemetry disabled. Refreshing reads Friday's local quota database and cached model catalog without spending provider credits. The timestamp shows the last successful read. Times use the device's time zone.

Choose a gateway, search for a model and switch between the last minute and last 24 hours for Groq or NVIDIA. Expand a model to see when the first reservation expires and when the window would clear without further calls. A Groq estimate includes any tighter balance from recent response headers. NVIDIA shows usage, any reported balances and cooldowns. Missing limits are unknown. Cloudflare shows one shared UTC-day balance, with confirmed Neurons and outstanding reservations by model. Earlier charges without model attribution remain in the shared total.

The [shipped configuration](configs/friday/config.toml) uses separate Groq quotas for each model within the organization. With `per_model = true` under `[intelligence.provider_limits.groq]`, each model gets its own rolling limits, header balances, cooldowns and one request per minute reserved for interactive Chat. The defaults are 10 requests/minute, 100 requests/day, 8,000 tokens/minute and 200,000 tokens/day. Check [your organization's limits](https://console.groq.com/settings/limits) before changing them. A quoted table such as `[intelligence.provider_limits."groq/allam-2-7b"]` overrides individual settings. ALLaM uses 6,000 tokens/minute. Its inherited requests/minute and tokens/day are local safeguards. See the [live counter check](docs/testing/groq-quotas.md).

Profiles that omit `per_model` or set it to `false` share the Groq limits and treat model tables as additional caps. Set `rpm`, `rpd`, `tpm` and `tpd` for request and token limits per minute and day. Zero disables that local limit. Under `[intelligence.provider_limits.nvidia]`, enter your own NIM limits if known. The empty table enables cooldowns only.

Friday reserves the estimated prompt plus the requested maximum completion before sending. Reported usage replaces the estimate, excluding reported Groq cache hits. A missing usage report can leave the reservation in place. Groq and NVIDIA counters use rolling windows in `quotas.db`, shared by processes using the same profile. Use a nonsecret `account` label per provider if switching organizations. Never use a key as a label. Resetting telemetry leaves these limits intact. Provider responses and external usage can still produce 429s.

[Vaaya Free](https://vaaya.ai/free-llm-api/gpt-oss-120b) shares **200,000 tokens per day and 30 requests per minute** across GPT-OSS 120B, DeepSeek V4.1 Flash, Gemma 4 26B A4B and GPT-OSS 20B. Under **Model quotas > Vaaya**, the daily total resets at midnight IST (18:30 UTC). The minute window keeps rolling. Friday reserves a padded input estimate plus the maximum output, replacing it with the reported token count when available. Other clients may use the same account. Friday only sends the four exact `:free` IDs. Reduce `rpm` or `tpd` in `[intelligence.provider_limits.vaaya]` to lower the caps. Setting either to zero or omitting the key disables Vaaya.

**Model quotas** also shows three shared credit budgets. Expand each model for its share of the total, including outstanding reservations.

| Gateway | Friday budget per profile | Eligible Chat models |
| --- | --- | --- |
| [Nabh Free](https://nabh.cloud/free-llm-api-india/) | ₹50 per calendar month (IST), 5 requests/minute and 500 per rolling day | GPT-OSS 20B for overflow or manual use |
| [FreeModel](https://freemodel.in/docs/free-plan) | 1,000,000 plan tokens over a rolling 30 days, 30 requests/minute, 400,000 tokens/minute and 3 concurrent requests | DeepSeek V4.1 Flash 1017 for overflow or manual use. Select Claude Haiku 5.5, Grok 4.7, GLM-5.3 Flash or GPT-6.2 Astra manually. GPT-6 Luna is under maintenance. |
| [Sarvam](https://docs.sarvam.ai/api/getting-started/pricing) | ₹100 once across all models, 50 requests/minute | Manually select Sarvam 105B, DeepSeek V4.1 Flash 1214 or Qwen 3.8 27B. The first two pause on 1 January 2027 IST until their introductory prices are updated in [credit_budget.py](src/friday/engine/credit_budget.py). |

Claim the FreeModel allowance on its dashboard every 30 days. Friday uses the higher [published Astra weights](https://freemodel.in/docs/pricing-and-tokens) of 4 plan tokens per input and 20 per output, counting reasoning at the full output rate. The local window can differ from the account cycle. A lower [FreeModel balance](https://freemodel.in/docs/rate-limits) constrains new requests for up to one hour. Nabh's reported balance can also reduce the remaining allowance.

These limits apply to Friday's local estimates. Other clients, account plans and rate changes can affect actual charges. Use free-only accounts to avoid consuming purchased credits. Preserve `quotas.db` and the account label across restarts to retain the lifetime cap. To lower a budget or disable a gateway, reduce `monthly_inr`, `plan_tokens` or `lifetime_inr` under its `intelligence.provider_limits` table. Zero disables it.

All [14 Cloudflare chat models](docs/testing/cloudflare-models.md) share **8,000 Neurons per UTC day**. Four have automatic roles in the standard profile. The remaining ten require manual selection. Change `neurons_per_day` under `[intelligence.provider_limits.cloudflare]` to a lower value or set it to zero to disable Workers AI. The [Workers AI allowance](https://developers.cloudflare.com/workers-ai/platform/pricing/) resets at 00:00 UTC. Friday shares an account-specific counter in the profile’s `quotas.db`, even when telemetry is off. Other profiles and external API clients have separate usage.

Friday reserves a conservative input allowance plus the full output limit before sending to Workers AI. Cloudflare’s reported Neurons replace the hold after a complete response. Missing usage and interrupted streams retain the hold. A request can therefore switch to another route before the counter reaches 8,000. Removing the quota database also removes the local enforcement history.

### Output length and prompt size

New web profiles use **Settings → Model Defaults → Max tokens → Auto**. Existing saved limits stay in effect. Move the slider fully left to use Auto. API clients can omit `max_tokens` for the same behavior. Friday uses the larger of the configured default and the complexity estimate. An explicit positive limit always wins. Short structured planning calls have a smaller allowance with extra room for reasoning and longer evidence. If the model reaches its limit during native Chat, Friday marks the response incomplete and stops before executing any proposed action in that response.

For supported NIM and Groq models, native Chat sends tool descriptions and parameter definitions in the function schemas. The system prompt retains tool names, destinations, permissions and confirmation requirements. Unknown models and custom prompts keep the original text catalog.

### Conversation compression

Native Chat prepares a temporary view of each conversation for every model step and fallback. It reserves space for the response and tool schemas, keeps the current question intact and gives priority to decisions and corrections. The model can inspect omitted conversation text and reopen excerpts of permitted search or file results for the current run. These local operations require no summarization API. Asking the model to read an excerpt can use an additional tool step.

Friday checks rolling token headroom, including Groq balances, and estimates how much input will fit the remaining Cloudflare Neuron allowance. Existing atomic admission checks still control every send. Set an optional positive `context_window` in a provider or model table under `[intelligence.provider_limits]` to enforce a known input-plus-output limit. Otherwise Friday uses registered model metadata when available and a soft target for unregistered models.

Under **Model quotas**, expand **Chat compression** to see the selected gateway's estimated before and after tokens by model for the last 24 hours. This requires local AI usage tracking and excludes unsuccessful attempts. The [offline comparison](docs/testing/context-compression.md) covers preserved evidence, token estimates and reproduction steps.

## Standalone landing page

The [landing page](frontend/landing/index.html) uses local artwork and a scripted Chat preview. It runs without the backend, provider keys or connected accounts.

From `frontend`, run `npm install` if needed, then `npm run dev:landing` and open [localhost:5174](http://localhost:5174/). Use `npm run build:landing` to create the static site in `frontend/landing/dist/` and `npm run preview:landing` to check it on port 4174. Both standalone previews send **Get started** to the main app on port 5173. When hosting just the static site, route `/chat` to your Friday app.

---

## Technical architecture

The [React and TypeScript client](frontend/src/components/Chat/InputArea.tsx) runs in a browser through Vite or in the [Tauri desktop shell](frontend/src-tauri). Both use the same local FastAPI server. The landing page and workspace share [brand styles](frontend/brand.css) and a [design guide](DESIGN.md).

### Upgrading an existing checkout

Run `uv sync --extra server` from the project root to install the renamed `friday-assistant` distribution. Keep any other extras you normally use. The CLI is `friday`, and Python clients can use `from friday import Friday`. The `jarvis` command and `openjarvis` imports remain available for existing scripts.

Use `FRIDAY_CONFIG` for the config file, `FRIDAY_HOME` for the profile directory and `FRIDAY_API_KEY` for the local server key. Each takes precedence over its earlier `OPENJARVIS_` equivalent. Existing profiles, browser storage and desktop credentials stay in place. No data migration is needed.

```mermaid
flowchart TD
    Chat["Chat"] <-->|JSON or event stream| API["FastAPI chat route"]
    Today["Today"] <-->|/v1/items| Items["FastAPI item routes"]
    API <--> Agent["Native agent"]
    Agent <-->|Reasoning| Router["Model router"]
    Router <--> Cloud["Groq, Cloudflare, NVIDIA NIM, Vaaya, FreeModel, Nabh or Sarvam"]
    Agent <-->|Reads and actions| Tools["Tool executor"]
    Tools <--> Web["External sources"]
    Tools <--> DB[("Local SQLite item store")]
    Items <--> DB
    Settings["Settings / Memory"] <-->|/v1/personal-memory| Memory[("Local SQLite personal history")]
    API <-->|Opt-in capture and recall| Memory
```

At startup, [`friday serve`](src/friday/cli/serve.py) loads the agent selected by `[server].agent`. The shipped `native_openhands` configuration requests `code_interpreter`, `web_search`, `file_read`, `calculator`, `think` and `item_store`. Check `GET /v1/capabilities` to see which tools loaded and which features are available elsewhere in the app.

### Choosing tools in Chat

Ask **“Which tools can you use?”** for the current list, what each tool does and what needs setup. To get work done, describe the outcome. Try **“A group of 17 split a bill of 843.75 with a 13% tip. What does each person owe?”** or **“Which of my saved projects are still underway?”** For a simple rewrite, Friday can answer directly.

The [live catalog](src/friday/tools/catalog.py) uses the tools attached to the running agent. It orders them by relevant terms in the request and keeps all eligible choices available. The model chooses by meaning from their descriptions and input fields in its usual chat turn. This adds no separate routing call. Exact local workflows still work without inference.

`GET /v1/capabilities` returns callable tools in `chat_tools`. Each entry includes its stable ID, description, input schema, required permissions, data destinations and readiness. `unavailable_tools` lists setup or confirmation problems. Disabled and policy-denied tools are omitted. A skill that needs a missing or disabled tool appears under **Needs setup**. A ready tool can still fail at execution, for example if a network service goes down. The selected chat model may receive tool results.

Configure the startup list with `[agent].tools` or the `[tools].enabled` override and restart the server. The host can also disable a binding on its running executor with `executor.catalog.set_enabled("web_search", False)`. This is an in-process control. The model cannot use it to grant itself access. Under an explicit policy, Today reads require `memory:read` and changes also require `memory:write`.

### Ask about Gmail and Notion

Open **Data Sources → Sources**. The [shipped configuration](configs/friday/config.toml) enables `connected_sources = true` under `[server]` for the native Chat agent. If you maintain your own configuration, add that setting and restart Friday. Keep your server profile private. Selections belong to that profile and apply to everyone using its Chat.

1. **Gmail** · Enable the Gmail API in your Google Cloud project. Create a Web application OAuth client with the exact redirect address Friday displays. Enter the client ID and secret in Data Sources and select a Google account. Friday requests [Gmail read-only access](https://developers.google.com/workspace/gmail/api/auth/scopes) separately. Google grants mailbox read access. Your selection in Friday limits indexing to up to 100 recent messages per [selected label](https://developers.google.com/workspace/gmail/api/reference/rest/v1/users.messages/list). The IMAP entry uses a separate general index.
2. **Notion** · Create an [internal connection](https://www.notion.so/my-integrations) with Read content. Share the relevant pages with it and enter the secret in Data Sources. Choose individual pages or [data sources](https://developers.notion.com/reference/query-a-data-source). A data source includes its rows and properties. Select child pages separately to include their text.
3. **Choose labels** or **Choose pages** · Select up to 20 entries per source and save. Once sync finishes, try “What did the organizers say about the poster in my inbox?” or “Does the deadline in my email match my notes?” Use **Re-sync** for changes. Friday flags snapshots older than 24 hours and highlights potentially conflicting deadlines.

The model sees your question. By default, Friday displays matching excerpts and links locally. Enable model summaries separately for each connection to send matching short excerpts, titles, senders and dates to the selected model, which may run in the cloud. Comparisons require both permissions for synthesis. Friday cannot send mail or edit pages through this tool.

You can connect one account or workspace per source at a time. Disconnect and reconnect to switch accounts or upgrade a legacy connection. **Turn off Chat access** removes the local Chat index while keeping the account connected. Disconnect also clears the local credentials. Existing answers stay visible in your chat history. Friday omits those excerpts from later Chat requests and automatic memory capture. To revoke access at the provider, remove the connection there too.

### Plan from email and notes and review a reply

After syncing Gmail and Notion, try “Check my inbox and notes about the conference, plan my day in two sessions and draft a reply for review.” You can also ask for a single source, a plan without a reply, or just an email reply. Leave out the topic to check recent selections. The combined workflow runs in native Chat with the standard prompt.

Friday checks up to three matches per requested source. It cites the records and uses the Today planner to fit review work alongside your tasks. A duration can prompt a question about session count. Answer “Make it one session” in the same conversation. The plan uses stated availability and eligible saved limits. Friday does not read a calendar or change Today. If related records have different deadlines, confirm the date with the sender. Multiple unrelated results keep separate dates. A stale, unavailable or incomplete source can leave a partial plan and hold back the reply.

For less explicit requests, the configured planning interpreter can see your question and relevant availability statements. Connected records and reply previews stay outside that model call. Friday assembles a local, editable starter reply from the original subject and deadline evidence. It can use your quoted wording after “saying” when dates agree. It never copies the body of a Notion page into an email. Open the original message to check the context and any Reply-To address.

- **Approve locally** keeps the edited text in Friday for copying. **Discard** removes the preview. Previews expire after 15 minutes or a server restart. Chat history keeps the source excerpts and a reference to the preview. Refresh the source selection and ask again if access changes.
- **Optional Gmail saving** is available after the first Gmail sync. Choose **Data Sources → Gmail → Allow draft saving with Google**. Use the same Google account and OAuth callback as the read-only connection. Grant read and [compose access](https://developers.google.com/workspace/gmail/api/auth/scopes) separately for this session. Google includes sending in compose access. Friday only uses this token to verify the account, recheck the original email and [create a draft](https://developers.google.com/workspace/gmail/api/reference/rest/v1/users.drafts/create). It keeps the token in memory for up to an hour. Turn off draft saving separately or restart Friday to drop that token. Only enable this on a trusted single-user server.
- **Approve & save in Gmail** creates one unsent reply. Select the original message when there are multiple matches. Check the account, recipient, subject, [thread](https://developers.google.com/workspace/gmail/api/guides/threads) and exact text first. Approval applies to that choice only. There is no Chat send action. Sending stays in Gmail.

If a save is unconfirmed, check Gmail Drafts before starting a new request. The local `connectors/reply-attempts.db` journal stores request and payload hashes plus outcomes. Friday reserves each request before calling Gmail and never automatically repeats a write. A new Chat request has its own ID. For API clients, supply a stable `request_id` and `conversation_id` across retries. Completed responses include a `reply_preview` reference when a draft is ready. Use `GET /v1/chat/replies/{reference}` to review it. Only an explicit approval at the separate review endpoint can save it.

### Add a skill from GitHub

1. Paste a public GitHub repository link into **Chat** or **Skills → Add from GitHub**. For a smaller selection, paste a GitHub folder link with a single-segment branch name, tag or commit. Friday reads selected text from a pinned revision. Review links expire after 15 minutes or a server restart.
2. Expand a skill. Check its source, license, requested tools, detected dependencies and credential names. Check **When should Friday use this?** too. The Chat model can see this description on future requests. Only approve content and descriptions you trust.
3. Choose **Approve, test and enable**. Friday checks the selected document locally and adds it to native Chat without restarting. Ask for the result in your own words. For example, enable the lead qualification playbook from [Sellbird](https://github.com/ethanplusai/sellbird) and ask “A prospect wants pricing but has no budget owner yet. What should I ask on the next call?”
4. Use **Skills** to test, disable, re-enable or remove an installation. **Review update** checks the original URL and lets you compare document changes before approval. One previous version is kept for rollback. A link pinned to a commit stays on that commit.

Friday reads `SKILL.md`, Markdown playbooks directly inside `skills/`, and simple `skill.toml` calculator workflows. When no skill is found, a supported README can be installed as a reference. An approved guide goes to the selected Chat model with the current question in a separate turn without tools. Long guides use the first 20,000 characters. Answers link to the reviewed revision. The local test checks that a guide loads or that a calculator workflow runs with sample inputs. It cannot verify the model’s answer quality.

Repository scripts, CLI programs, packages, plugins, credentials and MCP servers stay outside this installer. A guide about an external app cannot connect to that app. Requirement detection is best effort. Public GitHub limits apply, including up to 40 documents per preview, 96 KiB per document and 768 KiB total in Friday. Installations are local to the server profile in `.github-chat.json` under the configured skills directory. The native Chat agent and `skills.enabled` must be active.

### Run reviewed tools in Chat

Open **Skills → Tools in Chat**, expand one operation and review its access. Choose **Test and enable**. Each operation stays off until its check succeeds. Access lasts until you disconnect it or restart the Friday server. Grant access only on a trusted, single-user server. Anyone allowed to use that server's Chat can use its enabled operations. The connections share no grants with downloaded guides.

| Operation | Example request | Data and limits |
| --- | --- | --- |
| [Sellbird](https://github.com/ethanplusai/sellbird/blob/main/docs/agent-app.md) review queue | “Which leads and outreach drafts are waiting for me?” | Friday checks the local dashboard instance and uses the agent token for five read-only requests. Its offline MCP worker runs `show_needs_you` on redacted queue entries. Chat shows counts. Review, approval and sending stay in Sellbird. |
| [Agent Reach](https://github.com/Panniantong/agent-reach) GitHub | “What fix is proposed in https://github.com/owner/repo/issues/12?” | One public repository with README or one issue or pull request with up to 50 comments. A bare repository link still opens the installation preview. |
| Agent Reach YouTube | “Summarize the captions for this video” followed by a public link | One public player page and a matching timed-text track. English is preferred. Private, blocked or unavailable tracks can fail. Friday never downloads audio or uses transcription credits. |
| [LearnHarness](https://github.com/amosblomqvist/learnharness/blob/main/docs/plugin-authoring.md) study recommendation | “What should I practice next?” | A user-selected snapshot of up to 30 session summaries. Friday prioritizes unfinished work and then the oldest activity. Re-export to refresh. |

**Sellbird and Agent Reach.** Start Docker with Linux containers on the Friday server. From a trusted checkout, review the [build recipe](deploy/skill-runtime/Dockerfile) and [worker](deploy/skill-runtime/worker.py), then run the following once. The build downloads the two fixed, checksum-checked source archives, a Python base image and their dependencies. Build only from the supplied context. Dependency versions may change when rebuilding.

```sh
docker build -t friday-skills:v1 deploy/skill-runtime
```

Use a trusted local Docker daemon and image. Friday resolves this local tag to an image ID during setup and uses that ID until disconnected. It targets the default Windows Docker pipe or Linux socket. Each call starts a non-root, read-only container with a temporary scratch directory, CPU, memory, output and time limits, no host mounts and no direct network. Friday performs the approved reads outside the container. The Agent Reach CLI uses those cached responses. Public excerpts of up to 12,000 characters can go to the selected Chat model for a separate summary without tools.

For Sellbird, run the local dashboard and select the absolute path to its data folder on the server. The folder must already contain `dashboard.json` and `agent-token`. Never paste a token into Chat. Friday verifies the dashboard identity before sending the token to loopback. Reconnect after the dashboard restarts. Setup checks read the queue. Counts and study recommendations are formatted locally. Your question still goes to the Chat model for tool selection. Previous replies remain visible in Chat.

**LearnHarness.** Download the companion under Skills. Extract `friday-export/dist/` under `<learning data>/plugins/` in LearnHarness 0.9.3 or later. Review the [companion source](src/friday/skills/learnharness) before enabling this trusted local plugin. Use **Export for Friday** in LearnHarness, choose sessions and download the JSON. Select that file in Skills and review the titles before enabling access. The companion uses read-only `ctx.learning.listSessions()`. It exports titles, last activity, session type and unfinished-work indicators. Friday stores the selected summaries in memory for this server session. This path does not require Docker.

New GitHub repositories can still provide guides. Running arbitrary scripts, shell commands or MCP methods requires a separately reviewed adapter. See [integration verification](test.md#phase-xv-tool-execution) for offline coverage and live setup checks.

### How a chat request runs

1. **Build context.** The [chat route](src/friday/server/routes.py) reads the supplied messages and adds Friday's [runtime capabilities](src/friday/server/capabilities.py). The [working context](src/friday/agents/working_context.py) tracks the goal, constraints, corrections, candidate item IDs and last question. Under prompt pressure, the agent can shorten older turns and retrieve excerpts from the originals.
2. **Choose a path.** A first-turn request such as “List my open tasks” can go directly to the item tool with the standard prompt. For more complex requests, the [native agent](src/friday/agents/native_openhands.py) can alternate model calls and tool results for up to 10 turns in the shipped configuration.
3. **Execute and verify.** The [tool executor](src/friday/tools/_stubs.py) applies policy and cancellation checks. For supported changes, the [item tool](src/friday/tools/item_tools.py) checks the target and fields against the request. The server compares the actual results with the requested changes before confirming completion.
4. **Return progress.** Non-streaming chat returns JSON. Streaming chat uses server-sent events (SSE), including `tool_call_start`, `tool_result` and `request_interrupted`. Client-supplied `tools` select the caller-managed function-calling path and bypass the server agent loop.

### Cloud routing and recovery

The [model router](src/friday/engine/multi.py) starts Chat on `groq/openai/gpt-oss-120b`. When a Groq model reaches its limit before output starts, the [standard profile](configs/friday/config.toml) prioritizes remaining tool-capable Groq models (Qwen3.8 27B and GPT-OSS 20B) ahead of Cloudflare GPT-OSS 120B. Recent health can influence the order. ALLaM is eligible for text only after the Cloudflare route. Local quota checks can skip multiple full models without spending a network retry. The `rate_limit_of = "groq"` entry skips Cloudflare for other errors.

For eligible standalone public questions, Friday tries one of the four Vaaya models, then **FreeModel DeepSeek V4.1 Flash 1017**, then **Nabh GPT-OSS 20B**. This order follows the [public Chat benchmark](docs/testing/public-chat.md). These gateways come after the tool-capable Groq models and Cloudflare on rate limits, or before NVIDIA on other recoverable Groq failures.

Friday skips unavailable gateways, cooldowns and local quota denials without spending the single network retry. Recent latency cannot move a public gateway ahead of another. Sarvam and FreeModel GPT-6.2 Astra require manual selection.

[Vaaya retains request metadata and a scrubbed excerpt of the first user message](https://vaaya.ai/privacy). Friday restricts Vaaya, FreeModel, Nabh and Sarvam to short standalone public questions in English. It removes the server identity and permits only built-in public web search and verified search results. Previous turns, personal memory, email and connected workflows, custom prompts, project context and background jobs stay off all four gateways. These restrictions also apply to manual selection. Text filters can miss sensitive details. Keep private material out of public questions or disable the public gateways.

The [live compression comparison](docs/testing/context-live.md) found two recurring errors in six synthetic tasks. Both GPT-OSS endpoints missed a corrected meeting location and an eligible event. Nemotron got both right. This small sample motivated a selective second opinion. It did not measure the accuracy of the combined route.

Native Chat can ask NVIDIA Nemotron 3.5 Super VL 120B to check a completed Groq, Cloudflare, Vaaya, FreeModel or Nabh draft for complex reasoning, eligibility, constrained choices or conflicting updates. An automatic output suggestion that would consume the entire Groq minute drops to half the configured TPM (4,000 tokens in this profile). Explicit client limits still apply.

- The reviewer receives the draft, retained user turns and any eligible web search excerpts. These can include personal details. Friday skips background work, explicitly selected alternate models, NIM drafts, custom system messages, injected personal memory, private tool results and action receipts.
- The check allows one tool-free request, up to 1,024 output tokens and 12 seconds within the remaining Chat deadline. It uses the normal NIM quota controls. Corrections require a matching quote from the supplied evidence. On uncertainty, malformed output, timeout or quota refusal, Friday keeps the draft.
- The JSON response and final streaming event report `verification` as `passed`, `corrected`, `uncertain` or `unavailable` when checked. The model field identifies the drafter. Usage includes returned review tokens. Set `verification_model = ""` under `[intelligence]` and restart the server to disable these checks independently of normal fallback.

Managed agent runs, research, inbox processing and optional legacy fact extraction prefer Cloudflare GPT-OSS 20B when using the default model. Complex analysis and constrained optimization can use Qwen3.8 27B. Quick Capture uses Mistral Small 3.1 for validated item fields. See [task routing](docs/testing/cloudflare-models.md#task-routing) for the selection rules and configuration keys. If a task model cannot fit the shared budget, Friday tries the routine model and then Groq. An explicitly selected different model keeps its routing. Background and fallback providers can receive conversation and tool evidence. Existing consent checks still apply.

Native Chat shares one extra provider attempt across automatic retries and fallback switches for each message. Normal reasoning and tool steps are separate. If a fallback works, subsequent steps use that model for the rest of the message. An interrupted provider stream never restarts after emitting output. For transient errors without a usable fallback, Chat waits at most two seconds for a retry. Longer rate limits return a retry time when available. Manual retries still use the original request and conversation IDs.

For example, ask Friday to compare two links and save a registration task. If one required page fails, Friday can return the available findings and pause before saving. Use **Retry request** in the same chat. Friday checks current tool permissions, reuses eligible results and retries missing reads. If an external action might already have happened, check the affected service before starting a new request.

### API example

With the backend running, use this read-only example in PowerShell. It inspects the active tools, asks chat for open tasks and reads the same records through the item API. Use an available model from `GET /v1/models` if your configuration differs.

```powershell
$base = 'http://127.0.0.1:8005'
$capabilities = Invoke-RestMethod "$base/v1/capabilities"
$capabilities.chat_tools.name
$capabilities.features

$body = @{
    model = 'nvidia/nemotron-3.5-super-vl-120b-a12b'
    conversation_id = [guid]::NewGuid().ToString()
    request_id = [guid]::NewGuid().ToString()
    messages = @(@{ role = 'user'; content = 'List my open tasks' })
    stream = $false
} | ConvertTo-Json -Depth 5

$reply = Invoke-RestMethod -Method Post -Uri "$base/v1/chat/completions" -ContentType 'application/json' -Body $body
$reply.choices[0].message.content
$reply.tool_outcomes
(Invoke-RestMethod "$base/v1/items?item_type=task&status=open").items
```

For a follow-up, include the previous user and assistant turns in `messages`, keep the conversation ID and generate a new request ID. For a retry, resend the original messages and both IDs. The IDs identify the operation and do not authenticate the caller.

### Discover hackathons

Open **Hackathons** in the sidebar to browse the local catalog. **Refresh** fetches public Devpost and Devfolio listings. The dates at the left distinguish application deadlines, submission deadlines and event starts. Check the event site for the exact cutoff when only a date is available.

- Search by event, topic or location. Narrow the list by platform and format. **Saved filters** lets you create, edit, pause and delete named filters. **Matches** shows events that meet all your criteria. **Possible** shows which details are missing.
- **Interested** adds an open hackathon to Today or links one you already captured. **Joined** marks that same item in progress. Complete registration on the platform itself. Review the suggested deadline or clear it before choosing **Save to Today**. Only confirmed dates enter deadline reminders.
- **Tracking** shows linked listings in the current feeds. Use **Review date** if the organizer changes dates. Refresh preserves your edits. If a listing leaves the feeds, your item stays in Today.
- **Ignore** hides the listing from discovery while keeping existing tracked items and reminders. Choose **Ignored → Restore** to bring it back.

**Schedule** offers two separate opt-ins, both off by default. **Refresh daily** checks both feeds once per day at the chosen server time. If Friday starts after that time, it catches up for the current day. You can still refresh manually. A refresh already in progress blocks another from starting.

**Alert me about new matches** uses the first successful scheduled sync of each source as a silent baseline. After that, the sidebar shows an unread count and Hackathons shows the latest summary with event links. Only new, confirmed matches from saved filters qualify. Friday skips tracked and ignored events and defers alerts during quiet hours or reminder pauses. These alerts stay in the app. They never add items to Today or send email.

In Chat, try **“Show my hackathon matches”**, **“Show possible hackathon matches”** or **“Show my new hackathon matches”**. The last request reads the latest alert. All three use local results with source links. Ask for web research separately.

Discovery stores listings, choices, schedules and filter profiles separately from tracked items in the active `items.db`. No model or platform API key is required.

Moving from a local HackFind installation? [Preview and import saved filters](hackfind-integration.md#repeating-the-local-migration) with a fresh catalog and verified database backups.

<details>
<summary>Discovery API and PowerShell examples</summary>

Change the port if needed. If your server uses an API key, include its usual bearer header on each request.

```powershell
$catalog = 'http://127.0.0.1:8005/v1/hackathons'
(Invoke-RestMethod -Method Post -Uri "$catalog/refresh").sources
(Invoke-RestMethod -Uri "${catalog}?limit=20").events | Select-Object title, url
```

Save a named filter to match current and future results locally. A PUT replaces the named profile.

```powershell
$filter = @{ modes = @('in_person'); locations = @('India'); topics = @('AI') } | ConvertTo-Json
Invoke-RestMethod -Method Put -Uri "$catalog/profiles/student" -ContentType 'application/json' -Body $filter
(Invoke-RestMethod -Uri "${catalog}?match=matched").events | Select-Object title, reasons, url
(Invoke-RestMethod -Uri "${catalog}?match=possible").events | Select-Object title, missing, url
```

- Each active profile accepts `modes` (`remote`, `in_person`, `hybrid`), `locations`, `topics` and `keywords`. An event needs one match per specified field in any one profile. Missing location, mode or topic data can yield a possible match. Keywords search titles and summaries. Use `GET /v1/hackathons/profiles` to list profiles and `DELETE /v1/hackathons/profiles/{name}` to remove one.
- Browse by `source`, title (`q`), `match` (`matched`, `possible`, `other`, `unfiltered`), `limit` (1–200) and `offset`. Check each event’s `listings` for source links and dates. Devpost provides submission dates. Devfolio provides registration and event timestamps separately.
- Each refresh reports `ok`, `partial` or `failed` (HTTP 502). A failed feed keeps its last successful results. Check `sources` for errors and `last_success_at` before relying on cached deadlines.
- Read `GET /v1/hackathons/schedule` for settings, the last scheduled run and the latest alert. Replace settings with `PUT /v1/hackathons/schedule` using `enabled`, `local_time` (24-hour `HH:MM`) and `alerts`. Acknowledge an alert with `POST /v1/hackathons/schedule/read?day=YYYY-MM-DD` using its reported day.
- Pass `include_ignored=true` to include hidden listings. Send `event_id`, the listing’s current `revision` and an `action` of `interested`, `joined`, `ignore` or `restore` to `POST /v1/hackathons/actions`. On tracked items, omitting `due_date` preserves it and an explicit `null` clears it. To link an existing hackathon, include `item_id` and its `updated_at` as `item_version`. Re-read the listing and item after an HTTP 409 conflict.

</details>

### Storage and memory

| Data | Where it lives | How Friday uses it |
| --- | --- | --- |
| Current conversation | Messages supplied with the request | Reconstructs working context for that run. A conversation ID alone cannot restore the transcript. |
| Tasks, projects, hackathons and achievements | [`items.db`](src/friday/tools/item_store.py) in the local data directory | Chat and [Today’s item API](src/friday/server/item_routes.py) read and write the same SQLite records. |
| Pending chat retry | [Browser or desktop webview storage](frontend/src/lib/chat-retry.ts) | Retains the original messages and IDs for up to 24 hours. Session storage is the fallback. |
| Recovery evidence | SQLite tables in `items.db` | Keeps bounded tool outcomes, eligible web results and item receipts for 24 hours. Expired entries are cleaned up on later writes. Creation keys have separate retention. |
| Personal history | [`personal.db`](src/friday/memory/personal.py) in the local data directory | Stores facts, events, decisions, preferences, commitments, sources, relationships, search indexes and period summaries. The [Memory panel](frontend/src/pages/PersonalMemoryPanel.tsx) manages the default scope. |
| Legacy facts and documents | [Local facts](src/friday/memory/store.py) in `memory_facts.jsonl` and [SQLite document search](src/friday/tools/storage/sqlite.py) in `memory.db` by default | The local profile imports eligible facts once as private entries. Personal memory replaces the legacy background extractor. Document injection remains off in the shipped configuration. |

The [default data directory](src/friday/core/paths.py) is `~/.openjarvis`. Set `FRIDAY_HOME` to a directory outside the source tree to override it. `FRIDAY_CONFIG` selects the configuration file. Local storage still allows selected messages, tool results and relevant context to be sent to a configured cloud provider.

**Try personal memory.** Open **Settings → Memory** with the shipped configuration. Save “My capstone project is Aurora” and search for “capstone” there. Both operations stay local. Capture, chat recall, cloud processing and semantic search all start off.

To try recall in a new chat, mark the entry as shared and enable **Allow cloud processing** and **Use shared memories in chat**. Ask “What do you remember about my capstone?” Sharing allows eligible evidence to reach the configured model and its fallbacks. Ordinary chat messages can reach those providers regardless of memory settings. Use Settings for private notes.

Optional semantic search sends queries and eligible shared text to OpenAI and requires `OPENAI_API_KEY`. Indexed text search works without it. See the [memory guide](CONTEXT_AND_MEMORY.md#phase-v--build-searchable-personal-history) for the API, correction history, deletion limits and offline measurements.

---

## Implementation Status & Roadmap

All eight prototype phases are implemented. Friday now has cloud failover, capability awareness, verified actions, working context, personal memory, connected daily workflows, proactive assistance and read-only specialist reviews. Live provider, external delivery and installed desktop validation remain open. See the [eight-phase roadmap](AGENT_ROADMAP.md), [original scope](PLAN.md) and [project history](JOURNEY.md).

### Daily workflows

Try these in the default native chat with the built-in item tool.

- **“What can you do?”** shows the current chat tools, features on other screens and setup still needed. The same groups appear in the `workflows` field of `GET /v1/capabilities`.
- **“What needs my attention today?”** combines the morning brief, a reminder preview and unread notifications. The preview sends nothing.
- **“Capture task: Submit internship review tomorrow, then show my morning brief and reminders”** saves one task, reads it back and runs the reports. Use one short title and an optional trailing date such as `today`, `tomorrow` or `2027-01-05`.
- **“Show my routine suggestions”** lists pending proposals. Review and decide in **Today**.

Chat shows which tools are running and saves a step summary with the reply. If one report fails, Friday keeps the successful results and names the missing report. Use **Retry request** to preserve the original request identity. Sending a new message starts a new operation.

### Proactive assistance

Open **Today → Suggestions** to review up to three suggestions. Friday looks for upcoming or overdue work, finished projects and wins with a pending portfolio update, and routines awaiting approval. **Snooze until tomorrow** pauses a suggestion until the next local day. **Hide suggestion** hides that signal and keeps the underlying record. A changed due date can produce a new suggestion.

- **Assistance preferences** controls new learning, suggestion categories and the deadline window (0–14 days, default 2). Learning and suggestions start enabled. Quiet hours pause suggestions and scheduled reminders. You can also pause scheduled delivery separately. Existing approvals remain in place.
- **Learned rules → Review proposed routines** lets you accept, change or dismiss a reminder. Friday proposes a routine after three recent saves of one type or three recognized brief requests within 30 days. The default proposal is daily at 09:00. Three distinct dates on the same weekday produce a weekly proposal. You can change the time before approval or stop an accepted reminder later.
- **Scheduled reminders** shows the scheduler state and recent delivery results. Approved reminders may use configured email, Telegram and web channels while the server runs. Schedules follow the server's local time. Check unconfirmed channels before sending again.

Try **“What do you suggest today?”** or **“Show my reminder activity”**. Empty chat shows only a count. Reviewing or hiding that notice silences it in this browser for the rest of the day. It never sends a chat message.

For API clients, `GET /v1/repetitions/assistance` returns settings, suggestions and activity. Append `?summary=true` to fetch only the day and count. Send changed settings and the current numeric `version` with `PATCH` to the same endpoint. Use `POST /v1/repetitions/suggestions/{id}/respond` with the returned `day` and a `decision` of `snooze` or `dismiss`. Refresh on `409`.

### Specialist reviews

Choose **Review my week** in a new chat or **Discuss in Chat** on Today. Both fill in a question you can edit before sending. A completed local plan shows what to start with, why it fits, and which items fall outside the plan. Select a task to find it in Today. Open **Review details** for the full report, item IDs and tool activity. Incomplete reviews and reviews with web sources keep the full report visible.

Try **“Actually, make it one session.”** The revised suggestion shows what moved, was added or dropped out. It leaves Today and reminders unchanged. When personal memory is available, **Save limit as a preference** previews the recurring daily or weekly limit. **Save privately** confirms the save. Sharing and recall remain separate choices in **Settings → Memory**.

In the default native chat, try **“Prepare my weekly review”**. Friday checks active work and completed milestones awaiting portfolio updates, then proposes sessions for the next seven days starting today. **“Make that a 2-session plan”** revises the same review. The plan is advice. It leaves tasks, calendars and reminders unchanged.

- **“Plan my day”** or **“Plan my week in 3 sessions”** uses Today. Friday flags crowded dates and reports work that did not fit. The limit is seven sessions.
- **“Review my portfolio”** lists completed projects, hackathons and achievements marked for an update.
- **“Compare internships:”** followed by two or three space-separated public URLs compares excerpts and reported deadlines. **“Plan my week using these links:”** accepts one to three URLs. A revision needs **“using the same links”** to authorize another review of the earlier pages.

You can also ask **“What should I work on today after class?”** or **“Which of my finished projects should I put on my resume?”** The project question checks completed projects, including those already marked as updated.

**Planning around availability.** Try “I can only do one work session today” followed by “Plan my day”. Friday checks your current message and up to eight previous user turns for supported English constraints. “No work today” keeps today free, even in a weekly plan. Work that cannot fit before its deadline stays visible for review. A time window is a suggestion. Friday has no access to your calendar here.

**Natural phrasing.** Try “I've only got time for one session today” followed by “Plan my day”, or “How should I structure my day? I can squeeze in two blocks.” Friday handles familiar requests locally. For an unfamiliar day or week request or a possible missed limit, it can ask the configured chat model to interpret the request and selected recent user messages in one tool-free call. This may send those messages to a cloud provider. The interpreter gets no Today records, saved memories, assistant replies or tool output. Friday checks that the answer cites your words and fits the supported limits before the local planner uses it.

The [Friday configuration](configs/friday/config.toml) enables `planning_interpreter` under `[server]`. Other configurations default to off. Change the setting and restart the backend to switch it on or off. API clients can opt out per request with `"allow_planning_model": false`. This controls the planning interpreter only. When Friday detects an unresolved limit and interpretation is disabled, fails validation or takes too long (up to 30 seconds), it asks for a session count. Reply with a number from zero to seven.

**Following up.** In the same chat, try “Plan my day”, “Actually, I only have 30 minutes”, then “One”. Friday asks how many sessions fit and keeps the time budget with your answer. Say “What about tomorrow?” to plan the following day, or “Move the second one to tomorrow” to revise a specific suggested session. Work due earlier is flagged. These suggestions leave Today unchanged. For an unfamiliar correction, the interpreter can receive the latest message and the active planning period.

“The second one” selects an item from the last unambiguous list and checks its current details. If you already asked to mark an item done and Friday asked which one, that answer completes the status change through the usual item checks. A selection alone never confirms deletion. Try “Just the projects” after a portfolio review or “What about tomorrow?” after a morning brief.

The web chat includes each turn's original timestamp. Friday uses your chat time zone to retire yesterday's “today” limits and carry explicit “tomorrow” limits into the new day. API clients can send `timestamp_ms` (Unix milliseconds) on each chat message. Undated history is treated as current. “Start over” or “New topic” clears the previous plan and item references. This context comes from the conversation and is separate from saved preferences.

With **Allow cloud processing** and **Use shared memories in chat** enabled, the planner can also use confirmed, shared preferences such as “I prefer one session per day”. A local lookup extracts limits from eligible records in the active scope. The planner never sends those records to a model. Recent statements in chat take priority. Conflicting saved limits prompt a question.

The [coordinator](src/friday/agents/specialists/coordinator.py) uses the built-in item and web tools under current permissions. Portfolio reviews run locally. For research, the configured model may receive up to eight short passages per page to select a quote. The selector receives no tools, chat history or Today records. Friday shows direct excerpts and marks the review partial if screening flags sensitive text, if the model returns an invalid answer or if selection times out. Only supply pages you are comfortable sharing.

Check `specialists` in `GET /v1/capabilities` for available roles. Custom system prompts or caller-supplied tools can change routing. Chat returns `specialists` in JSON or `specialist_progress` events while streaming. A missing required page blocks the proposed plan. If a tool reaches its rate limit, wait for the reported delay before retrying. For `partial_delegation`, retry with the original messages and both IDs to reuse eligible pages under current permissions and refresh Today. See the [workflow checks](test.md#phase-viii-workflows).

### Agent reliability

| Situation | Expected behavior in supported workflows |
| --- | --- |
| “Create a task called Test Alpha” | Save a clear title, leave the deadline empty and offer to add details. A saved task alone cannot confirm a scheduled reminder. |
| “Mark the second one done” | Use the displayed list to identify a single target. Ask for clarification when references or duplicate titles are ambiguous. Check explicit IDs, corrections and recognized prohibitions before a write. |
| Multiple changes | Verify supported group commands by ID or title. For recognized requests to create two to five items of one type, count distinct saved IDs and report partial completion. |
| Research and actions | Keep recognized source-only requests read-only. For a dependent action, require usable results from the requested links first. The automatic check handles up to four links at a time. |
| Interrupted request | Stop queued work. A call already in progress may finish. Return confirmed receipts and eligible excerpts when available. Block blind replay of uncertain actions. |
| Repeated save | Reconcile matching independent saves even if their order changes. On a protected retry, reject conflicting details and missing originals. Check Today when an outcome is uncertain. |
| Chat without tools | Explain that a recognized item change or reminder request cannot be performed. Caller-supplied prompts and tools follow separate paths. |

### Retry controls for API clients

- Send a unique `Idempotency-Key` per operation for item creation, text capture, updates, deletion and manual reminder delivery. Reuse the key only for the same request. A replay of `POST /v1/items/capture` returns the original result, `409` for changed text or `410` after deletion.
- For `PATCH` and `DELETE /v1/items/{id}`, also send the last `updated_at` value in `If-Match`. Refresh on a conflict. Brief preferences and routine decisions accept a `version` in the request body. Use the last preference timestamp or the rule's latest decision timestamp, falling back to its creation time.
- Use `GET /v1/reminders/preview` for a dry run. **`POST /v1/reminders/run` can send real messages.** Check the returned status and channels. A repeated key with an outstanding or uncertain attempt can return `409`. Inspect the destination before deciding whether to send again.
- Telegram redelivery protection requires stable channel, chat and message IDs. Voice capture can recognize the same keyed recording before transcription. Each new hotkey recording has a new identity. Older requests without an attempt owner, unkeyed operations and custom integrations can still produce duplicates.

### v1 Status
1. **Cloud Model Setup & Tests:** Swappable NIM/Groq inference backed by [test_cloud_key_setup.py](tests/server/test_cloud_key_setup.py) and [test_cloud_endpoints.py](tests/engine/test_cloud_endpoints.py).
2. **Item Store (SQLite + Tool + API):** Tracks `hackathon`, `project`, `task`, and `achievement` items with title, type, due date, status, `needs_update` flag, and notes via [item_store.py](src/friday/tools/item_store.py), `item_store` agent tool, and `/v1/items` routes.
3. **Quick Capture Flow:** Windows `Right Ctrl` double-tap hotkey listener ([hotkey_listener.py](src/friday/capture/hotkey_listener.py)), configurable Whisper or Deepgram STT ([quick_capture.py](src/friday/capture/quick_capture.py)), Telegram `/capture` fallback ([telegram_fallback.py](src/friday/capture/telegram_fallback.py)), and `POST /v1/items/capture`.
4. **Smart Reminders:** Daily overdue/upcoming deadline checks and resume/portfolio update reminders ([service.py](src/friday/reminders/service.py)) with configured delivery and `/v1/reminders` routes.
5. **Personalized Reports:** Morning brief and custom reports ([morning_brief.py](src/friday/reports/morning_brief.py)) built from your saved items and remembered include/exclude preferences via `/v1/brief`.
6. **Repetition Learning:** [Learns daily and weekly patterns](src/friday/learning/repetition.py) from recent activity. New schedules require approval.

### Later / v2
- **Finance (Bills & Income):** Manual voice/text tracking of recurring or one-time bills and expected income (deferred to v2).
- **Achievement Prompts:** Post-win/project prompts to update resume or portfolio items.
- **Interactive Career & Workload Discussion:** Grounded in your saved item history.
- **Schedule Generation:** Daily/weekly time-blocking suggestions derived from open tasks and deadlines.

### Out of Scope
- Automated portfolio/resume file export.
- Local LLM inference (v1 uses cloud endpoints).

---

## Base Project & Attribution

This project is built on **[OpenJarvis](https://github.com/open-jarvis/OpenJarvis)** (*Personal AI, On Personal Devices*), created as part of the Intelligence Per Watt initiative at Hazy Research and the Scaling Intelligence Lab at Stanford SAIL.

<details>
<summary>Friday Citation</summary>

```bibtex
@misc{saadfalcon2026openjarvispersonalaipersonal,
      title={OpenJarvis: Personal AI, On Personal Devices},
      author={Jon Saad-Falcon and Avanika Narayan and Robby Manihani and Tanvir Bhathal and Herumb Shandilya and Hakki Orhun Akengin and Gabriel Bo and Andrew Park and Matthew Hart and Caia Costello and Chuan Li and Christopher Ré and Azalia Mirhoseini},
      year={2026},
      eprint={2605.17172},
      archivePrefix={arXiv},
      primaryClass={cs.LG},
      url={https://arxiv.org/abs/2605.17172}, 
}
```

</details>

## License

[Apache 2.0](LICENSE)

See [NOTICE](NOTICE) for attribution and [licensing preparation](docs/licensing/README.md) for the current redistribution review.
