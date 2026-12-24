# Free-model optimization checkpoints

Each phase has an offline check followed by a capped comparison on NIM (Nemotron 3.5 Super VL 120B) and Groq (GPT-OSS 120B). Tests use isolated snapshots, synthetic data, temperature zero, no personal memory and at most one outbound request per provider per version. Times in milliseconds include the complete Chat response. Counts come from provider usage, except explicit zeros for local work. Single observations cannot establish typical latency or reliability.

## 1. Local deadline lookups

Starting at `8c875856`, standalone requests for a concrete deadline in a single named source can use the authorized local index and citation renderer directly. No remote summary is requested. Requests that need interpretation, have prior context or specify multiple actions keep the existing routes. Search still rechecks access. No private results are cached.

127 offline tests passed, including the 70-case suite in JSON and streaming modes. Both modes verified four [single-source cases](../../tests/release/cases.py) with zero model calls, correct tools, facts and citations, no excluded reads and no writes. An offline streaming replay of `notes-only` took 604.37 → 359.12 ms with one simulated call → zero.

| Streaming notes-only case | Calls | Input | Output | Total | Client ms | Quality |
| --- | ---: | ---: | ---: | ---: | ---: | --- |
| NIM | 1 → 0 | 1,401 → 0 | 83 → 0 | 1,484 → 0 | 2,398.32 → 96.27 | 3/3 → 3/3 |
| Groq | 1 → 0 | 1,157 → 0 | 127 → 0 | 1,284 → 0 | 895.89 → 248.03 | 3/3 → 3/3 |

The baseline sent two live requests. With each provider selected, the optimized run had network access blocked. All four responses matched after removing the sync timestamp, including the June 9 deadline, correct Notion citation and exclusion of Gmail. This saves 2,768 tokens on these two checks. It does not imply the same savings on arbitrary private-source requests.
