"""Run as python -m tests.release from the checkout with dev and server extras."""

import argparse
import gc
import json
import logging
import math
import os
from pathlib import Path
from tempfile import TemporaryDirectory


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--provider", choices=("nim", "groq", "offline"), default="offline"
    )
    parser.add_argument("--cap", type=int, default=0, help="Maximum network attempts")
    parser.add_argument(
        "--rates",
        type=float,
        nargs=2,
        metavar=("INPUT", "OUTPUT"),
        help="USD per million tokens, if known",
    )
    parser.add_argument("--output", type=Path)
    parser.add_argument("--build", help="Release candidate identifier for verification")
    parser.add_argument("--compare", type=Path)
    args = parser.parse_args()
    if args.rates and not all(math.isfinite(n) and n >= 0 for n in args.rates):
        parser.error("Rates must be finite and nonnegative")
    provider = args.provider
    with TemporaryDirectory() as home:
        # OpenJarvis computes some default paths at import time.
        os.environ["OPENJARVIS_HOME"] = home
        os.environ.pop("OPENJARVIS_CONFIG", None)
        # Provider errors can contain account IDs. Print only normalized results.
        logging.disable(logging.CRITICAL)
        from .report import compare, report
        from .runner import MODELS, run_suite

        runs = {}
        previous = json.loads(args.compare.read_text()) if args.compare else {}
        for mode in ("json", "sse") if provider == "offline" else ("mixed",):
            rows = run_suite(Path(home) / mode, provider, args.cap, mode)
            current = report(rows, provider, MODELS[provider][0], args.rates)
            current["build"] = args.build
            runs[mode] = current
            print(mode, json.dumps(current["summary"]), flush=True)
            if args.compare:
                current["delta"] = compare(current, previous[mode])
                print("Changes", json.dumps(current["delta"]), flush=True)
            gc.collect()
        if args.output:
            args.output.write_text(json.dumps(runs, indent=2) + "\n", encoding="utf-8")
        return int(not all(r["summary"]["passed"] for r in runs.values()))


if __name__ == "__main__":
    raise SystemExit(main())
