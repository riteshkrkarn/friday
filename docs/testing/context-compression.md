# Native Chat context benchmark

This offline comparison replays the same synthetic conversations through Friday before and after token-aware compression. The baseline is the quota dashboard commit `3fe8367f`. The candidate uses the six compression phases. Both use the same [replay harness](../../tests/release/context_benchmark.py).

## What the benchmark measures

- A mock engine captures each prompt from the real native Chat loop with the Groq GPT-OSS 120B model ID and a 2,048-token output allowance. No provider, embedding or web requests are allowed. The test supplies synthetic search results and scripted tool calls.
- To keep the comparison stable across versions, each step counts the compact JSON characters of messages and tool schemas, divided by four and rounded up. The table sums every step, including follow-up calls. Runtime budgeting also considers UTF-8 size, model family, JSON punctuation, configured limits and current allowance.
- A check passes when an exact required passage appears in its source role in the final model input. Each step must retain the current request exactly. The harness checks the number of searches and model steps separately. It does not grade generated answers, measure real latency or predict billed usage.
- The sample deliberately includes repeated boilerplate, distinct project notes, corrections, a mid-paragraph deadline, several topics in one conversation, email and job constraints, and a two-search workflow. Results describe these regression cases only.

## Results

Friday used **7,796 fewer estimated input tokens (23.9%)** across 15 cases. Both versions took 17 simulated model steps, including the three-step tool loop. The candidate retained all 37 checked details. The baseline retained 28. Neither version made any live requests.

| Case | Before | After | Evidence before | Evidence after |
| --- | ---: | ---: | ---: | ---: |
| Short question | 488 | 488 | — | — |
| Project handoff | 1,929 | 2,022 | 7/7 | 7/7 |
| Station correction | 2,032 | 2,096 | 4/4 | 4/4 |
| Pronoun follow-up | 2,740 | 2,740 | 4/4 | 4/4 |
| Topic reset | 2,713 | 2,713 | 3/3 | 3/3 |
| Lantern workshop | 1,745 | 1,745 | 4/4 | 4/4 |
| Short page | 1,685 | 903 | 0/1 | 1/1 |
| Long page | 1,685 | 903 | 0/1 | 1/1 |
| Two sources | 2,762 | 1,096 | 0/2 | 2/2 |
| Long assistant reply | 3,249 | 999 | 2/3 | 3/3 |
| Tool loop (3 steps) | 5,030 | 2,996 | 0/2 | 2/2 |
| Project brief | 1,686 | 1,290 | 0/1 | 1/1 |
| Email permission reversal | 1,672 | 1,832 | 2/2 | 2/2 |
| Job criteria revision | 1,502 | 1,597 | 2/2 | 2/2 |
| Unstructured page | 1,682 | 1,384 | 0/1 | 1/1 |
| **Total** | **32,600** | **24,804** | **28/37** | **37/37** |

Four cases used 64–160 more estimated tokens because the selector retained more of the user's instructions and decisions. Four stayed unchanged. The largest reduction came from the long assistant reply, which fell from 3,249 to 999 while recovering the contact details. The tool loop fell from 612 + 1,677 + 2,741 to 612 + 1,023 + 1,361. Repetitive evidence benefits most from deduplication.

## Reproduce

Run `python -m tests.release.context_benchmark` from the repository root in Friday's Python environment. Run `python -m pytest -q tests/release/test_context_benchmark.py` for the evidence, budget, receipt and boundary checks. The replay has no live-provider mode.

For the baseline, leave the harness at the current version and put the archived application first on the Python import path. From the repository root, run this Python snippet in the same environment.

```python
import io
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import zipfile

with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
    archive = subprocess.check_output(
        ["git", "archive", "--format=zip", "3fe8367f", "src/friday"]
    )
    zipfile.ZipFile(io.BytesIO(archive)).extractall(folder)
    env = dict(os.environ, PYTHONPATH=str(Path(folder) / "src"),
               FRIDAY_HOME=folder, OPENJARVIS_HOME=folder, FRIDAY_RUN_CLOUD_TESTS="0")
    subprocess.run([sys.executable, "-m", "tests.release.context_benchmark"],
                   env=env, check=True)
```

## Scope and limitations

Native Chat builds a temporary prompt for each step. JSON and streamed Chat both use the same synchronous agent loop. This leaves raw engine requests, specialist prompts and the permanent transcript alone. Recovery depends on the history supplied by the client and current tool access. The source reader holds only successful built-in search and file reads during the run. It rechecks access before returning an excerpt.

The selector uses local text matching. It can miss an indirect correction or a fact with no matching term. A model may ignore visible evidence or request additional excerpts, which can increase model calls. Compressed user history disables writes. Action receipts, user permissions and the current request take priority over the soft size target. Known hard limits can cause a local refusal. The router can switch providers on quota exhaustion under its existing policy.

The quota dashboard compares estimated full and prepared input per successful native Chat step over 24 hours. This measures compression against the unabridged input, whereas the benchmark compares against the previous implementation, which already shortened history. Both estimates differ from provider usage. The dashboard includes tool schemas and counts successful excerpt lookups. Only numeric counts enter local usage records. The optional external exporter does not receive the comparison.
