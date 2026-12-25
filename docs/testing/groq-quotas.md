# Groq quota verification

On 25 December 2026 between 08:09:27 and 08:09:30 UTC, four sequential chat completions used one Groq credential, the same synthetic prompt and an eight-token completion limit. All returned HTTP 200. The calls used 199 total tokens including prompt tokens. The table records response headers immediately after each call.

| Groq model | Daily request limit | Requests left | Request reset | Tokens/minute |
| --- | ---: | ---: | --- | ---: |
| `openai/gpt-oss-120b` | 100 | 40 | 14h24m0s | 8,000 |
| `openai/gpt-oss-20b` | 100 | 99 | 14m24s | 8,000 |
| `qwen/qwen3.8-27b` | 100 | 99 | 14m24s | 8,000 |
| `allam-2-7b` | 100 | 99 | 14m24s | 6,000 |

The daily counter changed from 40 remaining to three independent readings of 99. A single shared 100-request counter could not produce those readings in three seconds. These are historical observations for one organization. API keys in the same organization share its quotas.

[Groq's rate-limit documentation](https://console.groq.com/docs/rate-limits) defines the request headers as requests per day and the token headers as tokens per minute. It lists 10 requests per minute and 200,000 tokens per day for both GPT-OSS models and Qwen. The check did not exhaust any quota or measure those two limits. For ALLaM, Friday keeps those values as configurable local ceilings until the organization confirms them.

## Friday behavior

The [standard profile](../../configs/friday/config.toml) applies a separate budget to each Groq model. A local denial can skip multiple models. An actual provider 429 still uses the single shared recovery attempt when switching. A successful fallback remains selected for subsequent steps of that message. No stream is replayed after output begins.

The [ALLaM model card](https://console.groq.com/docs/model/allam-2-7b) lists JSON mode, so Friday reserves it for text fallback. Cloudflare retains its shared 8,000-Neuron cap.

## One-day simulation

An offline simulation used a fresh SQLite ledger for each row, the shipped quota settings, successful calls 65 seconds apart and no cached tokens. It filled each Groq model independently, with no inference traffic. Each total is an alternative workload.

| Input + actual output | Reserved output per call | Three tool-capable models | All four for text |
| --- | ---: | ---: | ---: |
| 1,000 + 300 | 2,048 | 300 | 400 |
| 2,000 + 500 | 2,048 | 237 | 316 |
| 2,000 + 500 | 500 | 240 | 320 |

With the default 2,048-token output reservation, the 80th medium request needs 4,048 tokens of headroom and only 2,500 remain. A smaller request can still fit. The simulation measures Groq capacity alone. Actual routing can use Cloudflare before ALLaM, and a single user message can trigger several model calls. External traffic, tool context and provider limits can reduce these counts.

Run the [quota](../../tests/engine/test_quotas.py), [header forecast](../../tests/engine/test_quota_forecast.py) and [routing](../../tests/engine/test_cloudflare.py) tests offline with `python -m pytest tests/engine/test_quotas.py tests/engine/test_quota_forecast.py tests/engine/test_cloudflare.py`.
