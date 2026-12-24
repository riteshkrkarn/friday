# Cloudflare chat models in Friday

The [account catalog](https://developers.cloudflare.com/api/resources/ai/subresources/models/methods/list/) returned 54 models on 24 December 2026. Of 27 text-generation entries, 14 are candidates for a common text chat test on Workers Free. Listing a candidate does not confirm successful inference, latency, tool reliability or answer quality.

**Groq stays first for interactive chat.** Only [GPT-OSS 120B](cloudflare-gpt-oss.md) has been compared on both hosts. It remains the Cloudflare model for background work and Groq rate limits. The other 13 are available by explicit selection. They are excluded from automatic managed-agent selection and the configured fallback chain.

## Chat candidates

Friday uses `cloudflare/owner/model`. Workers AI receives `@cf/owner/model`. The native tools column reflects the catalog's function-calling flag. The adapter only sends text and omits unsupported reasoning effort settings. The last two columns show reservation rates in Neurons per million tokens.

| Friday ID | Native tools | Input | Output |
| --- | :---: | ---: | ---: |
| `cloudflare/openai/gpt-oss-120b` | Yes | 31,818 | 68,182 |
| `cloudflare/openai/gpt-oss-20b` | Yes | 18,182 | 27,273 |
| `cloudflare/meta/llama-3.3-70b-instruct-fp8-fast` | Yes | 26,668 | 204,805 |
| `cloudflare/meta/llama-4-scout-17b-16e-instruct` | Yes | 24,545 | 77,273 |
| `cloudflare/meta/llama-3.2-11b-vision-instruct` | No | 4,410 | 61,493 |
| `cloudflare/zai-org/glm-4.7-flash` | Yes | 5,500 | 36,400 |
| `cloudflare/ibm-granite/granite-4.0-h-micro` | Yes | 1,542 | 10,158 |
| `cloudflare/qwen/qwen3.8-27b` | Yes | 40,909 | 290,909 |
| `cloudflare/qwen/qwen2.5-coder-32b-instruct` | No | 60,000 | 90,909 |
| `cloudflare/google/gemma-4-26b-a4b-it` | Yes | 9,091 | 27,273 |
| `cloudflare/aisingapore/gemma-sea-lion-v4-27b-it` | No | 31,876 | 50,488 |
| `cloudflare/mistralai/mistral-small-3.1-24b-instruct` | Yes | 31,876 | 50,488 |
| `cloudflare/daily-co/phonellm-mini-alpha-2` | Yes | 5,455 | 21,818 |
| `cloudflare/mistral/mistral-7b-instruct-v0.2-lora` | No | 127,273* | 606,061* |

\* The [Mistral LoRA entry](https://developers.cloudflare.com/workers-ai/models/mistral-7b-instruct-v0.2-lora/) has no matching row in the [Neuron pricing table](https://developers.cloudflare.com/workers-ai/platform/pricing/). For admission Friday uses the largest published text input and output rates as a precaution. These are estimates. The other rows use published uncached rates. A successful call settles at reported usage. Unknown or interrupted calls keep their reservation.

Every model shares Friday's 8,000-Neuron UTC-day limit for the configured account and profile. Other profiles and external clients can also consume the Workers Free allowance. A large output limit can make a request ineligible even when a shorter one would fit.

## Compare all candidates

Run the preview from the repository root with Friday's Python environment. It lists two requests per model and their estimated Neuron reservations without reading credentials or sending requests.

```powershell
.venv\Scripts\python.exe -m scripts.benchmark_cloudflare
```

For a live comparison, use the same `FRIDAY_HOME` and `FRIDAY_CONFIG` as your server. For the [standard setup](../../README.md) the command is

```powershell
$env:FRIDAY_CONFIG = Join-Path (Get-Location) 'configs\friday\config.toml'
.venv\Scripts\python.exe -m scripts.benchmark_cloudflare --run
```

This uses up to two concurrent requests, temperature zero and a 768-token output limit. Every model receives identical fictional conversation histories about a corrected hackathon shortlist and a job deadline in India. The harness supplies no callable tools, personal data or account integrations. It makes one attempt per case through the budgeted Cloudflare adapter. Other providers cannot answer on a model's behalf.

The JSON report records exact structured-answer matches, completion times, reported usage, errors and truncation. A `budget_skipped` row means the reservation did not fit. The preview total of approximately 3,635 Neurons adds the initial reservations for all 28 requests. Actual usage can be much lower after settlement. Missing usage keeps the full hold. The two cases screen for basic instruction following. They cannot establish native tool reliability or justify automatic routing on their own.

## Other catalog entries

The remaining text-generation entries are outside this comparison. Keep them out of the chat adapter until their access and task requirements are met.

| Reason | Catalog IDs after `@cf/` |
| --- | --- |
| Workers Paid | `thinkingmachines/inkling-2-small`, `deepseek-ai/deepseek-v4.1-flash-1214`, `deepseek-ai/deepseek-v4.1-flash-1017`, `zai-org/glm-5.3` |
| Separate access application | `swiss-ai/apertus-v1.5-8b`, `utter-project/eurollm-9b-it` |
| Content moderation | `meta/llama-guard-3-8b` |
| Structured decisions | `cloudflare/clairic-flash`, `cloudflare/clairic`, `cloudflare/clef`, `cloudflare/clef-2`, `cloudflare/clef-omni`, `cloudflare/clef-flash` |

The other 27 entries serve separate tasks. These include seven embedding models, three classifiers or rerankers, seven image generation or captioning models, eight speech or voice models and two translation models. They require different inputs and scoring.

When refreshing the catalog, compare the account's text-generation entries with [the model registry](../../src/friday/engine/cloudflare_models.py), verify free access and pricing, then update the picker labels and the tests. New IDs must be reviewed before a request can use the shared budget.
