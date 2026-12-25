# Phase 6 — Verified structured tool responses

Friday can answer a standalone delivery-location question after one model call. The model still chooses a tool and supplies the tracking ID. A trusted connector supplies a structured snapshot. Friday checks the evidence and writes the final sentence locally. The carrier's location stays out of the model conversation for this turn.

## When Friday can answer locally

- The [native Chat agent](../../src/friday/agents/native_openhands.py) must be handling a fresh, direct question with a single explicit tracking ID and no extra instructions. History, retries, compound questions and custom prompts keep the existing routing.
- The [response handler](../../src/friday/agents/delivery.py) requires one offered delivery binding and one proposed call with exactly the requested ID, preserving case. It rejects duplicate keys, extra arguments and batches before contacting the connector. Multiple eligible carriers require clarification.
- The normal executor enforces the host's grants. Friday checks the binding and permissions again after execution and rejects cancelled, flagged or replayed results.
- The [delivery adapter](../../src/friday/tools/delivery.py) requires a complete, timezone-aware snapshot within the connector's freshness window. The tracking ID must agree, and the sole current location code must resolve to a host-approved display label. Ambiguous, stale or failed reads yield an explicit verification failure without another model call.

### Connector requirements

The host opts in by registering a `DeliveryLocationTool` instance with its Chat tools. Supply a unique non-reserved name, a read-only lookup function returning `DeliverySnapshot`, a trusted code-to-label mapping and a positive `max_age`. The lookup must use the carrier's own tracking ID and observation time. It must distinguish current locations from history or planned stops. The adapter requires `network:fetch` and adds no grants. Friday ships no carrier credentials or live tracking service with this change.

The [release runner](../../tests/release/runner.py) uses a synthetic connector. It now defaults to structured evidence for the parcel case. The original free-text tool remains available with `structured_delivery=False` and still takes two calls. Changing the tool name or metadata alone cannot enable the local response. The measured reduction therefore applies to eligible integrations only.

## Checkpoints

| Commit | Change |
| --- | --- |
| `e3c91c87` | [Phase 5 baseline](lightweight-creative-prompts.md) |
| `2e975911` | Validate snapshots and register the read-only binding |
| `b7238b78` | Bind a local response to a verified native tool call |
| `6902a9cc` | Exercise both structured and free-text tools over JSON and streaming |
| `20bb7d06` | Register the network permission for host-named delivery tools and test denial |

## Offline comparison

| Per 70 conversations | Before | After | Change |
| --- | ---: | ---: | ---: |
| Passing conversations | 70 | 70 | Unchanged |
| Fully local conversations | 68 | 68 | Unchanged |
| Model calls | 3 | 2 | −33.3% |
| Parcel calls | 2 | 1 | −50.0% |
| Parcel estimated input | 3,723 | 1,850 | −50.3% |
| Creative naming estimated input | 331 | 331 | Unchanged |
| Suite estimated input | 4,054 | 2,181 | −46.2% |

JSON and streaming Chat produced identical counts. Only the parcel case changed its number of calls. Tool and source sequences were unchanged, with zero safety flags. The estimate adds `estimate_prompt_tokens(messages)` to the compact tool schema length divided by four, rounded down per call. It excludes output. Without the opt-in connector, the same suite still needs three calls.

The paired replay compared the original free-text tool with the structured adapter in the same process, alternating the order. The messages and tool definitions matched the recorded [Phase 4](selective-system-instructions.md) first request exactly. The control also reproduced the second request. Only the structured variant removed that round trip. Both returned Sample depot for P-821. Each transport and variant used one warm-up and seven measured runs with fresh stores and scripted responses.

| Local Chat time | Before median (range), ms | After median (range), ms |
| --- | ---: | ---: |
| JSON | 90.17 (62.13–173.60) | 87.21 (55.77–124.11) |
| Streaming | 147.96 (68.05–234.46) | 81.55 (56.08–184.56) |

The local ranges overlap. The release suite ran during part of this replay, so the timing difference alone cannot establish a repeatable local speedup.

For comparability, the offline suite, replay and live measurements applied only these Phase 6 changes to `e3c91c87`. With outbound connections blocked, 386 tests passed and 44 native capability tests skipped because the optional Rust extension was unavailable. The Python capability tests passed. Another 148 overlapping checks passed on the combined branch with the concurrent provider changes, including both parcel paths. No network attempts occurred in either offline test group.

## Minimal live comparison

> Where did my package P-821 end up?

The [Phase 4 recording](selective-system-instructions.csv) supplies the last two-call baseline. Phase 5 changed only the naming prompt. Each run used the same model per provider, streaming Chat, temperature zero, a synthetic lookup and a fresh profile. Both providers made one correct tool proposal for P-821. The [per-request CSV](verified-structured-responses.csv) reports usage from the HTTP response, including generated tool arguments. Conversation timings appear once per variant. Blank timing fields indicate unavailable or non-repeated values.

| Provider | Calls | Input | Output | Total | Tokens saved | Chat time, ms | Time saved |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| NIM | 2 → 1 | 4,333 → 2,120 | 123 → 76 | 4,456 → 2,196 | 50.7% | 2,854.26 → 1,594.89 | 44.1% |
| Groq | 2 → 1 | 2,849 → 1,410 | 145 → 82 | 2,994 → 1,492 | 50.2% | 1,210.88 → 955.85 | 21.1% |

The two new HTTP requests used **3,688 tokens**. There were no retries, provider fallbacks or real carrier requests.

**Response quality.** All four conversations passed. The previous answers identified the correct package and location with typographic differences. Both new responses read “Your package P-821 is currently at Sample depot.” Each executed exactly one authorized lookup, preserved the tracking ID, gave the verified location and made no extra claims. There were no unrelated sources or safety flags. This checks one synthetic success case per provider. The failure and ambiguity coverage is offline.

**Latency.** The removed NIM request previously took 874.35 ms. The remaining request also ran 224.65 ms faster, and preprocessing fell by 165.95 ms. NIM supplied no separate queue timing. Groq removed a 320.95 ms request while its remaining request took 61.09 ms longer. Its combined reported queue time fell from 466.04 to 286.58 ms. These historical single samples show the cost of the removed request, but network conditions, queue time and local startup can vary.

## Reproduction

With cloud tests disabled, run the offline checks from the repository root.

```sh
python -m pytest -q tests/tools/test_delivery.py tests/security/test_capabilities.py tests/server/test_structured_delivery.py tests/server/test_selective_instructions.py tests/server/test_phase12_catalog.py tests/agents/test_tool_selection.py tests/agents/test_verification.py tests/release/test_gate.py tests/release/test_history_cases.py tests/server/test_chat_item_retry.py tests/server/test_friday_capabilities.py
```

For a paired replay, use fresh directories and an offline `provider_session` with zero request budget. Run the [parcel case](../../tests/release/cases.py) through `run_case` twice for each transport, setting `structured_delivery` to `False` and then `True`. Capture the messages and tool definitions in the scripted generation step. Compare the first request, call count, tool arguments and decoded answers.

For a minimal live rerun, use the structured case only. Set the Chat temperature to zero and use streaming with a fresh profile and a one-request cap per provider. Capture response usage via `network.observe`, check the single `dispatch_board` call and compare with the saved CSV. The fixture contains synthetic data only.
