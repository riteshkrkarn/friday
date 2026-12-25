# How Friday meters AI calls with MetricAI

This is the learning guide for Friday's MetricAI integration. Start with the five-call run below to understand how a single task becomes several usage records. For the short setup checklist, see [MetricAI in Friday](metricai-integration.md).

[Worked example](#1-follow-one-real-agent-run) · [Counting rules](#2-decide-what-counts) · [Code walkthrough](#3-how-the-implementation-works) · [Live results](#4-reconcile-the-eight-live-runs) · [NVIDIA diagnosis](#first-preserve-the-public-model-id) · [Custom pricing](#6-how-to-configure-and-verify-a-direct-nvidia-rate) · [Setup and tests](#7-run-the-integration-and-troubleshoot-it-later)

**What worked.** Friday exported individual provider attempts, grouped them by run, and preserved the original NVIDIA model ID after normalization. The dashboard counts matched the retained attempts for all eight runs we checked. Groq showed nonzero costs.

**What remains open.** Three successful NVIDIA calls still showed ₹0.000 after normalization. We found a provider mismatch in the custom price configured later. We prepared a direct NVIDIA pricing request. We have no confirmation that anyone saved it or verified a new charge.

| Question | Evidence to check |
| --- | --- |
| Did Friday call an AI provider? | Inspect the provider attempt, outcome and reported usage in Friday. |
| Did MetricAI receive each attempt once? | Compare the run ID, individual event IDs and attempt counts. Exclude the session close. |
| Did MetricAI price it correctly? | Check the workspace, provider, model, usage units, applicable rate and unrounded cost. |

## 1. Follow one real agent run

The dashboard showed **5 calls** for `native_openhands` run `f9b52b5d…6ee753`. Friday's saved delivery records explain that number. Each row had a distinct event ID and the same session ID.

| Turn | Attempt kind | Provider | Result | Input tokens | Output tokens |
| ---: | --- | --- | --- | ---: | ---: |
| 1 | `initial` | Groq | Failed | Unknown | Unknown |
| 2 | `retry` | Groq | Failed | Unknown | Unknown |
| 3 | `retry` | Groq | Failed | Unknown | Unknown |
| 4 | `fallback` | NVIDIA | HTTP 200 | 739 | 161 |
| 5 | `initial` | NVIDIA | HTTP 200 | 921 | 46 |

Groq tried `openai/gpt-oss-20b` three times. The agent then switched to NVIDIA Nemotron and made one more call on NVIDIA. Turn 5 starts a new model operation within the same task, so its label is `initial` again. The three failed attempts have no recorded HTTP status or usage. We cannot infer a particular error code or token charge from those records.

The two successful calls reported **1,660 input tokens and 207 output tokens**. A sixth record, `session_close`, told MetricAI that the run had ended. It carried no usage. Counting database rows without checking the record type would give six calls instead of five.

## 2. Decide what counts

We narrowed the original request for visibility into every API call to **AI provider usage only**. One Friday request can produce zero, one or many attempts. Counting incoming backend requests would lose that distinction.

| Activity | What Friday records for MetricAI |
| --- | --- |
| Planning, generation, verification or a tool calling a model | One attempt per observed provider call, with the caller's context |
| A provider SDK resends a request, or Friday switches models | A new attempt with its own ID in the same run |
| Streaming text, tool-call fragments and a final usage frame | One attempt. Cumulative usage snapshots replace earlier values. |
| An interrupted provider stream | One interrupted attempt with whatever usage the provider reported |
| Embeddings, AI search, image or speech services | The actual AI call and available units such as tokens, credits, images, characters or audio seconds |
| A backend route, browser stream, local calculator, cache hit or local quota refusal | No AI usage event for that activity |
| Retrying delivery of a saved MetricAI event | The same event ID again, with no new inference |

Friday can keep backend timing and other diagnostics locally. A provider stream failing during generation is relevant to that AI attempt. A backend connection error alone does not create an extra model call.

## 3. How the implementation works

```text
Friday task or chat                    one session_id
  └─ agent steps, specialists, tools    role, step and parent context
      └─ model router and client        observe each provider send
          └─ Attempt.finish()           one idempotency_key per attempt
              └─ UsageMonitor
                  ├─ local AI usage    Friday dashboard
                  └─ SQLite outbox     worker → MetricAI.track() → acknowledgement
Last active step finishes              session_close if the run had AI calls
```

1. **Create the run.** A scope shares the session across nested calls. Each attempt retains the run until it finishes. A late worker can finish after the caller exits. A run with no AI attempts produces no exported session.
2. **Observe the provider.** Raw HTTP clients use metered request and streaming helpers. On supported SDK clients, scoped HTTP hooks catch retries hidden inside a single SDK method call. The router marks fallback attempts. This is why counting only calls to an agent's `run()` method would undercount.
3. **Capture usage.** Friday reads provider-reported numbers before any local estimates. A final streaming frame can contain usage and no text. Missing counts stay unknown in the export. A local input estimate, when available, is stored separately. Cached input is already part of total input.
4. **Deliver independently.** A worker reads saved events from SQLite and calls MetricAI's manual tracking SDK. Friday disables overlapping SDK instrumentation, buffering and delivery retries. The worker waits for a successful acknowledgement before marking a row delivered and keeps the session close behind earlier pending events.

### Why there are two kinds of retries

Suppose a provider times out and the next provider answers. Friday creates events A and B. MetricAI accepts B, but the acknowledgement is lost. Friday resends **B with the same idempotency key**. A receiver that deduplicates by that key sees two AI attempts across three delivery attempts. Friday never calls the model again to repair a telemetry delivery.

This design targets one recorded event per observable attempt. It relies on [MetricAI's idempotency behavior](https://metricai.live/docs/platform/idempotency), persistent storage and visibility into the provider client. A full queue or storage failure can lose records. External runners may expose only assistant-message reports. Friday cannot reconstruct invisible retries from an aggregate token total.

### Where to read the code

| Read in this order | What to look for |
| --- | --- |
| [Metering core](src/friday/core/ai_metering.py) | `scope`, `_Run`, `Attempt`, `_SDKCall`, `_request` and `invoke` |
| [Native agent](src/friday/agents/native_openhands.py), [router](src/friday/engine/multi.py), [cloud clients](src/friday/engine/cloud.py), [NIM](src/friday/engine/nim.py) | Where a task becomes a provider attempt and switches routes |
| [Usage monitor](src/friday/telemetry/ai_usage.py) and [outbox](src/friday/telemetry/metricai_export.py) | Local history, the unique event ID, ordered delivery, acknowledgement and replay |
| [Server endpoint](src/friday/server/app.py) and [AI usage panel](frontend/src/components/Dashboard/AIUsage.tsx) | How Friday displays recent calls, local pricing labels and delivery health |
| [Metering tests](tests/telemetry/test_ai_metering.py) | How mock transports make retries, fallback, cancellation and lost acknowledgements reproducible |

## 4. Reconcile the eight live runs

The times and rupee amounts below come from the dashboard shared on **25 December 2026**. The attempt counts and token figures come from the retained SQLite outbox. IDs are abbreviated. The single-call checks used `friday-metricai-check`. The two agent tasks used `native_openhands`.

| Time | Run | What happened | Calls | Known input / output | Displayed cost |
| --- | --- | --- | ---: | ---: | ---: |
| 00:52 | `c610c746…33a74d` | Groq GPT-OSS 20B | 1 | 85 / 40 | ₹0.002 |
| 00:52 | `c0f8a2e6…688823` | NVIDIA stream, private ID | 1 | 28 / 34 | ₹0.000 |
| 00:52 | `d650af8a…b92958` | Groq GPT-OSS 120B | 1 | 85 / 42 | ₹0.003 |
| 00:58 | `c84859cd…96b4e2` | Groq failures | 14 | Unknown | ₹0.000 |
| 01:01 | `f9b52b5d…6ee753` | Groq retries, NVIDIA fallback and follow-up | 5 | 1,660 / 207 | ₹0.000 |
| 01:10 | `b43c2b73…e6da3b` | NVIDIA, normalized ID | 1 | 32 / 44 | ₹0.000 |
| 01:10 | `396e4240…e4ed0c` | NVIDIA stream, normalized ID | 1 | 29 / 37 | ₹0.000 |
| 01:10 | `87d20f7f…9198e9` | NVIDIA stream, normalized ID | 1 | 28 / 192 | ₹0.000 |

**How strong is the evidence?** The outbox held 25 attempt records and 7 session closes, all marked delivered. The dashboard also totaled 25 calls. The earlier 14-call run had 14 distinct failed Groq attempts, a gap at turn 4 and no retained close record, even though the dashboard showed Completed. The records do not explain that gap. Use the five-call run to study the successful fallback. A Completed badge alone cannot tell you whether a model answered.

These are historical routes. Friday's [current configuration](configs/friday/config.toml) can select different providers for chat, background tasks and fallbacks. A fresh chat may take a different path.

## 5. Why NVIDIA showed ₹0.000

The first three calls gave us a useful comparison. The same integration showed small costs for Groq and zero for NVIDIA. We investigated two separate pieces of information that MetricAI uses to look up a rate.

### First, preserve the public model ID

NVIDIA NIM returned a deployment name different from the model Friday requested. Removing only `private/` would still lose `-vl`. Friday therefore uses the requested public ID for NVIDIA when available and saves the reported ID in metadata. The application still receives the original provider response.

This is the relevant portion of the normalized event for run `b43c2b73…e6da3b`.

```json
{
  "provider": "nvidia",
  "model": "nvidia/nemotron-3.5-super-vl-120b-a12b",
  "input_tokens": 32,
  "output_tokens": 44,
  "metadata": {
    "original_model_id": "private/nvidia/nemotron-3.5-super-120b-a12b"
  }
}
```

If only a private NVIDIA identifier is available, Friday removes the leading `private/` and retains the original. It cannot recover missing parts of the public model name by guessing. Other providers keep their own model handling.

The three normalized calls reported **89 input and 273 output tokens** in total. The underlying costs were also zero, which ruled out dashboard rounding for those checks. The ID change worked. Pricing still needed investigation.

### Next, match the provider and the workspace

The saved custom model in **Personal → Settings → Model pricing** was marked **Ready** under **OpenRouter**. We checked the Add model form and found no NVIDIA choice. The model name begins with `nvidia/` in both cases, but the provider field identifies the service Friday actually called.

| Field | Friday's direct NIM call | Saved custom entry |
| --- | --- | --- |
| Provider | `nvidia` | `openrouter` |
| Model | `nvidia/nemotron-3.5-super-vl-120b-a12b` | `nvidia/nemotron-3.5-super-vl-120b-a12b` |
| Kind | `chat` | `chat` |

Under [MetricAI's manual tracking rules](https://metricai.live/docs/guides/manual-tracking), an event can count even when no matching rate is available. The OpenRouter entry cannot price direct NVIDIA calls. It was added after the original tests, so it also cannot explain or change those historical amounts. A zero cost by itself does not establish whether a provider offered free usage or a price was missing.

## 6. How to configure and verify a direct NVIDIA rate

**Status at handoff.** We checked the [model pricing guide](https://metricai.live/docs/settings/model-pricing) and [API schema](https://api.metricai.live/openapi.json). The API describes `provider` as a string. We did not submit a pricing change. Acceptance of a custom `nvidia` item and the resulting price still need a live check.

1. **Choose the right workspace.** Find the workspace that owns Friday's [API key](https://metricai.live/docs/settings/api-keys). The runs we inspected were in Personal. An owner or admin can write rates. A personal rate does not apply to a project key.
2. **Choose the rate's meaning.** Use your actual contracted rate for accounting. If your direct endpoint is free and you want actual spend, preserve that distinction. The example below uses an estimated replacement cost of **$0.15 input and $0.47 output per million tokens**. Those example prices do not establish an NVIDIA charge. Check the [model listing](https://build.nvidia.com/nvidia/nemotron-3.5-super-vl-120b-a12b) and your agreement before using them. Workspace pricing can affect wallet charges.
3. **Use the matching item.** In [Model pricing](https://metricai.live/dashboard/settings/model-pricing), search all providers for `nemotron-3.5`. If NVIDIA is now available, choose it, select Chat and enter the full public model ID. If a matching card already exists, review its fields before creating another.
4. **If the picker still omits NVIDIA**, the API route for a new item is shown below. The earlier read-only request with Friday's telemetry key returned HTTP 401 and asked for a signed-in session. Use an authorized dashboard session. Keep login tokens, API keys and cookies out of source files, screenshots and chat.

| Scope | Create an item on `https://api.metricai.live` |
| --- | --- |
| Personal | `POST /v1/workspace/cost-rates/items` |
| Project | `POST /v1/projects/{project_id}/cost-rates/items` |

The following example reproduces the **Personal workspace** approach we discussed. It makes a real pricing change if confirmed. Review both rates and the destination first. Only use it on the signed-in MetricAI dashboard if you understand the request. If browser policy blocks console scripts or the service rejects the provider, use MetricAI support to register the item.

```javascript
// Personal workspace only. Replace the example estimates with approved USD rates.
(async () => {
  if (location.origin !== "https://metricai.live") {
    throw new Error("Open the MetricAI dashboard first.");
  }
  const api = "https://api.metricai.live";
  const item = {
    provider: "nvidia",
    kind: "chat",
    item_id: "nvidia/nemotron-3.5-super-vl-120b-a12b",
    fields: [
      { rate_key: "input", rate_usd: "0.15", currency: "USD" },
      { rate_key: "output", rate_usd: "0.47", currency: "USD" }
    ]
  };
  const rates = item.fields.map(f => f.rate_key + " $" + f.rate_usd).join(", ");
  if (!confirm("Add Personal pricing for " + item.item_id + " at " +
      rates + " per million tokens?")) return;

  const session = await fetch(api + "/api/auth/csrf-token", {
    credentials: "include"
  });
  if (!session.ok) throw new Error("Check your dashboard sign-in.");
  const { csrfToken } = await session.json();
  if (!csrfToken) throw new Error("Missing CSRF token.");

  const result = await fetch(api + "/v1/workspace/cost-rates/items", {
    method: "POST",
    credentials: "include",
    headers: { "Content-Type": "application/json", "X-CSRF-Token": csrfToken },
    body: JSON.stringify(item)
  });
  console.log("Pricing request HTTP status", result.status);
})();
```

On success, refresh Model pricing and verify the provider, model and both effective rates. If you get **401**, sign in again. For **403**, check permissions and the active session. For **400 or 422**, check the item and validation response. If the result is uncertain, look for the saved item before submitting again.

### Verify the calculation on a new call

Pricing changes apply to **new events only**. Make one small call that actually reaches NVIDIA, record its new session ID, and check the provider and reported tokens. Compare the unrounded USD amount before comparing the rounded INR display.

```text
USD = (input tokens × input rate + output tokens × output rate) / 1,000,000

Example using the three normalized calls as practice data
    = (89 × 0.15 + 273 × 0.47) / 1,000,000
    = $0.00014166
```

This is a hypothetical estimate for those token counts. Their recorded historical cost remains zero. Another idea discussed was supplying an explicit USD cost per event. Friday's current exporter leaves pricing to MetricAI.

## 7. Run the integration and troubleshoot it later

### Enable export in a fresh checkout

Friday pins the optional SDK in [pyproject.toml](pyproject.toml). The shipped TOML sets `[metricai].enabled = false` and resolves `env_file = "../../.env"` relative to the TOML file. The two settings belong together in the ignored root `.env`. Keep an existing working key in place.

```dotenv
FRIDAY_METRICAI_ENABLED=true
METRICAI_API_KEY=<your-workspace-key>
```

When the file contains the switch, Friday reads the key exclusively from that file. This prevents an unrelated process key from silently receiving this workspace's usage. With no file switch, the TOML flag controls export and the process environment supplies the key. Restart Friday after a change. Set the file switch to `false` to disable export while keeping local usage tracking available.

From the repository root in PowerShell, start the server with the required extras.

```powershell
$env:FRIDAY_CONFIG = Join-Path (Get-Location) 'configs\friday\config.toml'
uv run --extra server --extra inference-cloud --extra metricai friday serve
```

The exporter sends usage and attribution metadata, including an opaque installation identity. It excludes prompt and response text, tool arguments, raw provider errors and API keys from usage records. Keep keys on the server. Review [MetricAI data privacy settings](https://metricai.live/docs/settings/data-privacy) before enabling other capture features.

### Locate a problem

Open **Friday → Dashboard → AI usage** or read `GET /v1/telemetry/ai` on the running Friday server. Match its session ID with [MetricAI Runs & Traces](https://metricai.live/docs/dashboard/runs).

| Symptom | First check |
| --- | --- |
| Local calls appear, but MetricAI is empty | Inspect `exporting`, the paired settings, the optional SDK and the selected workspace. Local recording operates independently. |
| Delivery is delayed | Inspect `queued`, `retrying` and `error`. Queue counts include session closes. A retry here resends telemetry only. |
| An attempt appears missing | Check `dropped`, `local_dropped`, storage availability and whether a local quota blocked the send. Check whether an external runner exposed individual attempts. |
| Too many calls | Compare distinct IDs and attempt kinds. Look for a second proxy or automatic SDK tracker observing the same provider. |
| Tokens appear with zero cost | Check the provider, public model ID, scope, units and rate creation time. Test with a fresh event. |
| Friday displays `unchecked` | Local `[metricai.pricing]` labels such as `verified`, `free` and `unpriced` describe review status. They cannot set a remote price. |

The local monitor keeps about seven days of AI history. The separate `metricai.db` outbox defaults to 10,000 pending records per key and retains the latest 200 delivered records. It retries with backoff and resumes after restart with the same database and key. Drain it before key rotation because pending events stay bound to the original credential. Inference can continue during an export outage. After-the-fact metering alone cannot enforce a hard budget.

### Practice without spending money

Run the offline tests in a prepared development environment. The providers and ingestion endpoint use test doubles.

```powershell
.\.venv\Scripts\python.exe -m pytest -q tests/telemetry/test_ai_metering.py
```

**31 tests passed** when this guide was prepared. For a short reading exercise, open [the test file](tests/telemetry/test_ai_metering.py) and trace these cases.

1. `test_agent_sdk_retries_then_one_fallback` uses a calculator and mocked provider timeouts. Find why the calculator result adds no model event, then compare provider call counts with unique event IDs.
2. `test_lost_ack_after_fallback_cannot_rebill_or_repeat_inference` simulates a lost acknowledgement and restart. Find the repeated delivery key and verify the two providers were each called once.
3. `test_nim_price_id_and_original_reach_metricai` checks the requested ID, the unchanged provider response, the exported metadata and the local dashboard record. The streaming tests cover usage arriving in a later frame.

These tests verify Friday's behavior against controlled responses. Only a new live call after the correct workspace rate is saved can verify the outstanding NVIDIA pricing question.
