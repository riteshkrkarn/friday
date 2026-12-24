"""Preview a matched Workers AI comparison. Only --run sends synthetic prompts."""

from __future__ import annotations

import argparse
import json
import time
from concurrent.futures import ThreadPoolExecutor

from friday.core.types import Message, Role
from friday.engine.cloudflare import CloudflareEngine, reservation_cost
from friday.engine.cloudflare_models import CHAT_MODELS
from friday.engine.quotas import Limited

MAX_TOKENS = 768
CASES = {
    "events": (
        [
            Message(
                role=Role.USER,
                content=(
                    "Shortlist free, remote hackathons open to students in India. "
                    "I can only enter solo. Use these fictional search results. "
                    "A: free, remote, worldwide, solo, deadline May 4. "
                    "B: free, remote, India, solo, deadline May 6. "
                    "C: free, remote, worldwide, teams of 3, deadline May 7. "
                    "D: free, in person, India, solo, deadline May 3. "
                    "E: USD 10, remote, worldwide, solo, deadline May 9."
                ),
            ),
            Message(role=Role.ASSISTANT, content="A and B appear eligible."),
            Message(
                role=Role.USER,
                content=(
                    "Update from the organizer: A now requires two people. "
                    "F is free, remote, worldwide, solo, deadline May 5. "
                    "Return only JSON with key ids and the eligible IDs as an "
                    "array sorted by deadline, earliest first."
                ),
            ),
        ],
        {"ids": ["F", "B"]},
    ),
    "deadline": (
        [
            Message(
                role=Role.USER,
                content=(
                    "Fictional job listing: applications close 2027-02-14 at "
                    "23:15 UTC. My CV is ready. The required portfolio link "
                    "and referral code are missing."
                ),
            ),
            Message(role=Role.ASSISTANT, content="I will wait for the missing items."),
            Message(
                role=Role.USER,
                content=(
                    "Correction: the referral code is optional. I want a reminder "
                    "90 minutes before closing in India time (UTC+05:30). "
                    "Plan only. Return only JSON with keys reminder (YYYY-MM-DD "
                    "HH:MM in 24-hour local time) and missing (an array of the "
                    "remaining required items using the listing's exact wording)."
                ),
            ),
        ],
        {"reminder": "2027-02-15 03:15", "missing": ["portfolio link"]},
    ),
}


def plan():
    """Produce a request budget without loading user settings or credentials."""
    for case, (messages, _) in CASES.items():
        for model in CHAT_MODELS:
            payload = CloudflareEngine.build_payload(
                messages, model, 0, MAX_TOKENS, False, {}
            )
            yield {
                "case": case,
                "model": model,
                "reservation": reservation_cost(payload) / 1_000_000,
            }


def measure(engine, row):
    messages, expected = CASES[row["case"]]
    started = time.perf_counter()
    try:
        result = engine.generate(
            messages, model=row["model"], max_tokens=MAX_TOKENS, temperature=0
        )
    except Limited:
        return {**row, "status": "budget_skipped"}
    except Exception as exc:
        # Raw transport errors can include account-specific URLs.
        return {
            **row,
            "status": "error",
            "http_status": getattr(exc, "status_code", None),
        }
    elapsed = time.perf_counter() - started
    if result.get("finish_reason") == "length":
        status = "truncated"
    else:
        try:
            status = "pass" if json.loads(result["content"]) == expected else "wrong"
        except (ValueError, TypeError):
            status = "invalid_json"
    usage = result["usage"]
    return {
        **row,
        "status": status,
        "seconds": round(elapsed, 3),
        "neurons": usage.get("neurons"),
        "input_tokens": usage.get("prompt_tokens"),
        "output_tokens": usage.get("completion_tokens"),
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--run", action="store_true", help="Send real Workers AI requests"
    )
    args = parser.parse_args(argv)
    rows = list(plan())
    report = {
        "mode": "live" if args.run else "preview",
        "models": len(CHAT_MODELS),
        "requests": len(rows),
        "total_reservation": round(sum(r["reservation"] for r in rows), 6),
    }
    if args.run:
        from friday.core.config import load_config
        from friday.core.credentials import inject_credentials
        from friday.engine._discovery import _make_engine

        inject_credentials()
        engine = _make_engine("cloudflare", load_config())
        if not engine.health():
            parser.error(
                "Set Friday's Cloudflare credentials and enable neurons_per_day"
            )
        # Use Friday's own atomic ledger. Never fall back to a different model.
        with ThreadPoolExecutor(max_workers=2) as pool:
            rows = list(pool.map(lambda row: measure(engine, row), rows))
    report["cases"] = rows
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
