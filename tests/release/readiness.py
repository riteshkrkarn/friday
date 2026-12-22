"""Check reports and a reviewed seven-day client log for the same candidate."""

import argparse
import json
from datetime import date, timedelta
from pathlib import Path

from .report import SUITE, summarize
from .runner import MODELS


def week_passed(days):
    """One row per date covering both clients. Do not count repeated or future dates."""
    if len(days) != 7:
        return False
    dates = sorted(date.fromisoformat(row["date"]) for row in days)
    return (
        dates[-1] <= date.today()
        and dates == [dates[0] + timedelta(days=i) for i in range(7)]
        and all(row["web"] == row["installed_windows"] == "pass" for row in days)
    )


def verified(data, provider, mode, build):
    rows = data["rows"]
    expected = {mode} if mode != "mixed" else {"json", "sse"}
    return bool(
        build
        and data.get("build") == build
        and data["suite"] == SUITE
        and data["provider"] == provider
        and data["model"] == MODELS[provider][0]
        and {r["transport"] for r in rows} == expected
        and summarize(rows, provider, data["rates"])["passed"]
    )


def check(folder):
    candidate = json.loads((folder / "week.json").read_text(encoding="utf-8"))
    build = candidate["build"]
    checks = {"clients": week_passed(candidate["days"])}
    for provider in MODELS:
        data = json.loads((folder / f"{provider}.json").read_text(encoding="utf-8"))
        for mode in ("json", "sse") if provider == "offline" else ("mixed",):
            checks[f"{provider}-{mode}"] = verified(data[mode], provider, mode, build)
            if provider == "offline":
                delta = data[mode].get("delta", {})
                checks[f"comparison-{mode}"] = all(
                    type(delta.get(key)) in (float, int)
                    for key in ("median_ms", "p95_ms", "calls", "cost_usd")
                )
    return checks


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    try:
        results = check(parser.parse_args().folder)
    except (OSError, ValueError, TypeError, AttributeError, KeyError) as error:
        raise SystemExit(
            f"Missing or invalid evidence ({type(error).__name__})"
        ) from None
    print(json.dumps(results, indent=2))
    raise SystemExit(int(not all(results.values())))
