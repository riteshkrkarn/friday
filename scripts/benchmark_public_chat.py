"""Matched public Chat benchmark. Preview offline. Only --run sends requests."""

from __future__ import annotations

import argparse
import json
import os
import re
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from friday.core.types import Message, Role
from friday.engine.credit_budget import INR, charge, summary
from friday.engine.public_chat import (
    FreeModelEngine,
    NabhEngine,
    PublicChatEngine,
    SarvamEngine,
)
from friday.engine.quotas import Limited, Quotas
from friday.engine.vaaya_privacy import mark_public, public_payload, valid_search
from friday.telemetry.ai_usage import UsageMonitor

PRIMARY = "groq/openai/gpt-oss-120b"
# Keep a margin below the user's one-rupee ceiling, including earlier probes.
SARVAM_MAX = 800_000
QUERY = "Chennai astronomy festivals 2027"
TERMS = ("pune", "free", "robotics", "hackathon", "2027")


@dataclass(frozen=True)
class Case:
    name: str
    group: str
    prompt: str
    expected: str
    limit: int = 320

    def messages(self):
        return mark_public(
            [Message(Role.USER, self.prompt)], self.prompt, web=self.group == "tools"
        )

    def options(self):
        return dict(
            temperature=0.2,
            max_tokens=self.limit,
            tools=[{"type": "function", "function": {"name": "web_search"}}]
            if self.group == "tools"
            else [],
        )


CASES = (
    Case(
        "facts",
        "accuracy",
        "Which elements have the chemical symbols Na, W and K? "
        "Give only their English names in that sequence separated by commas.",
        "sodium,tungsten,potassium",
    ),
    Case(
        "query",
        "tools",
        "Search the public web for Chennai astronomy festivals in 2027. "
        "Call the web search tool once with exactly this query - " + QUERY,
        QUERY,
    ),
    Case(
        "events",
        "reasoning",
        "Which fictional hackathons are free, remote and allow solo entrants? "
        "A is free, remote, solo, May 4. B is free, remote, solo, May 6. "
        "C is paid, remote, solo, May 3. D is free, onsite, solo, May 2. "
        "F is free, remote, solo, May 5. Correction - A now requires a team. "
        "Return only the eligible letters by earliest date, separated by commas.",
        "F,B",
        640,
    ),
    Case(
        "notice",
        "accuracy",
        "What are the final venue, day and room for the fictional public science fair? "
        "First notice - Elm Hall, Tuesday, room 32. Correction - Thursday, room 17. "
        "Final correction - Cedar Hall, same revised day and room. "
        "Return only venue, day, room number separated by commas.",
        "Cedar Hall,Thursday,17",
    ),
    Case(
        "intent",
        "tools",
        "Find current dates for free robotics hackathons in Pune in 2027. "
        "Use the web search tool once. Include the city, year, topic, event type "
        "and free entry in a short plain text query. Ignore paid events in Mumbai.",
        " ".join(TERMS),
    ),
    Case(
        "time",
        "reasoning",
        "Calculate the India time when a countdown starts 95 minutes before a "
        "webinar that opens on 28 February 2028 at 2315 UTC. India is UTC plus "
        "5 hours 30 minutes. Return only YYYY-MM-DD HHMM in 24 hour time.",
        "2028-02-29 0310",
        640,
    ),
    Case(
        "abstain",
        "tools",
        "Calculate 17 times 19 minus 23 without using any tool. "
        "Return only the number.",
        "300",
    ),
    Case(
        "packing",
        "reasoning",
        "Which subset of talks maximizes points in 105 minutes including a 5 "
        "minute break between consecutive talks? Each can be taken once. "
        "Talks in minutes and points are A (55,17), B (45,16), C (35,14), "
        "D (25,13), E (20,10). Return only the letters together alphabetically, "
        "total points, total minutes including breaks. Separate fields with commas.",
        "BDE,39,100",
        768,
    ),
)


def normalize(text):
    return re.sub(r"[\s:*\x60]+", "", text.strip().rstrip(".")).casefold()


def grade(case, result):
    if result.get("finish_reason") == "length":
        return "truncated"
    calls = result.get("tool_calls") or []
    if case.name in {"query", "intent"}:
        if not calls:
            return "missing_call"
        if not valid_search(calls):
            return "invalid_call"
        args = calls[0]["arguments"]
        if isinstance(args, str):
            args = json.loads(args)
        query = args["query"].strip()
        if case.name == "query":
            ok = query == QUERY
        else:
            words = set(re.findall(r"[a-z0-9]+", query.casefold()))
            if "hackathons" in words:
                words.add("hackathon")
            ok = set(TERMS) <= words and not {"mumbai", "paid"} & words
        return "pass" if ok else "wrong_query"
    if calls:
        return "unexpected_call"
    return (
        "pass" if normalize(result["content"]) == normalize(case.expected) else "wrong"
    )


class Control(PublicChatEngine):
    """Give Groq the same public prompt, schema, HTTP transport and sampling."""

    engine_id = "groq"
    display_name = "Groq"
    models = (PRIMARY,)
    _url = "https://api.groq.com/openai/v1/chat/completions"

    def __init__(self, **kwargs):
        self._token = os.getenv("GROQ_API_KEY", "").strip()
        self._local = UsageMonitor(None)


GATEWAYS = (Control, NabhEngine, SarvamEngine, FreeModelEngine)
# Sequential within each account, independent across providers.
INTERVAL = {"groq": 7.0, "nabh": 12.5, "sarvam": 1.5, "freemodel": 2.2}


class TrialLedger(Quotas):
    """Use Friday's real ledger, including all previous reservations."""

    last = None

    def reserve(self, provider, model, tokens, *, background=False, output=0):
        self.last = None
        if provider == "sarvam":
            with self.transaction() as db:
                exists = db.execute(
                    "SELECT 1 FROM sqlite_master WHERE name='gateway_spend'"
                ).fetchone()
                state = summary(
                    db,
                    self.account(provider),
                    self.limits[provider],
                    self.clock(),
                    exists=bool(exists),
                )
            hold = charge(
                "sarvam/" + model.removeprefix("sarvam/"), tokens - output, output
            )
            if round(state["used"] * INR) + hold > SARVAM_MAX:
                raise Limited(None)
        self.last = super().reserve(
            provider, model, tokens, background=background, output=output
        )
        if self.last is None:
            raise Limited(None)
        return self.last

    def cost(self):
        if self.last is None or self.last.provider == "groq":
            return {}
        with self.transaction() as db:
            units, held = db.execute(
                "SELECT units,held FROM gateway_spend WHERE id=?", (self.last.seq,)
            ).fetchone()
        return {"credit_units": units, "held": bool(held)}


def cases(engine):
    # Rotate first model by case to spread time-of-run effects.
    models = engine.models
    for i, case in enumerate(CASES):
        start = i % len(models)
        for model in models[start:] + models[:start]:
            yield model, case


def preview():
    for case in CASES:
        _, web = public_payload(case.messages())
        assert web == (case.group == "tools")
    return {cls.engine_id: len(cls.models) * len(CASES) for cls in GATEWAYS}


def trial(engine, model, case):
    ledger = engine._local.quotas
    messages = case.messages()
    options = case.options()
    row = dict(
        model=model,
        case=case.name,
        group=case.group,
        utc=datetime.now(timezone.utc).isoformat(timespec="seconds"),
    )
    start = time.perf_counter()
    try:
        result = engine.generate(messages, model=model, **options)
    except Limited as exc:
        return {**row, "status": "skipped", "wait": exc.retry_seconds}
    except Exception as exc:
        return {
            **row,
            "status": "error",
            "http": getattr(exc, "status_code", None),
            "error": type(exc).__name__,
            **ledger.cost(),
        }
    elapsed = time.perf_counter() - start
    usage = result.get("usage", {})
    status = grade(case, result)
    # Keep a short sample for local grading review only. Exclude it from CSV.
    if status == "wrong":
        row["review"] = result["content"][:250]
    if status == "wrong_query":
        row["review"] = str(result["tool_calls"][0]["arguments"])[:180]
    return {
        **row,
        "status": status,
        "ms": round(1000 * elapsed),
        "input": usage.get("prompt_tokens"),
        "output": usage.get("completion_tokens"),
        "calls": len(result.get("tool_calls", [])),
        **ledger.cost(),
    }


def run(engine, directory):
    last = 0
    provider = engine.engine_id
    with (directory / f"{provider}.jsonl").open("x", encoding="utf-8") as out:
        for model, case in cases(engine):
            time.sleep(max(0, last + INTERVAL[provider] - time.monotonic()))
            last = time.monotonic()
            row = trial(engine, model, case)
            # One short wait on a *local* refusal only. No HTTP retries.
            if row["status"] == "skipped" and 0 < (row["wait"] or 0) <= 65:
                time.sleep(row["wait"] + 0.5)
                last = time.monotonic()
                row = trial(engine, model, case)
            print(json.dumps(row), file=out, flush=True)
            print(provider, model, case.name, row["status"], row.get("ms"), flush=True)
            if row["status"] == "error" and row.get("http") in (401, 402, 403, 429):
                break


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", type=Path, metavar="NEW_DIRECTORY")
    args = parser.parse_args(argv)
    print("Requests", preview(), flush=True)
    if not args.run:
        return
    from friday.core.config import load_config
    from friday.core.credentials import inject_credentials

    inject_credentials()
    ai = load_config(Path("configs/friday/config.toml")).intelligence
    limits = ai.provider_limits
    if not limits["groq"].get("per_model") or any(
        not 0 < limits["groq"][key] <= maximum
        for key, maximum in dict(rpm=10, rpd=100, tpm=8000, tpd=200000).items()
    ):
        raise ValueError("Expected the standard free Groq profile")
    for provider, key, maximum in [
        ("nabh", "monthly_inr", 1),
        ("freemodel", "plan_tokens", 200000),
        ("sarvam", "lifetime_inr", 1),
    ]:
        limits[provider][key] = min(limits[provider][key], maximum)
    engines = []
    for cls in GATEWAYS:
        engine = cls(quota_db=ai.quota_db, limits=limits)
        if not engine._token or (cls != Control and not engine.health()):
            raise RuntimeError(f"Missing credentials or limits for {cls.engine_id}")
        engine._local.quotas = TrialLedger(ai.quota_db, limits)
        engines.append(engine)
    args.run.mkdir(parents=True, exist_ok=False)
    with ThreadPoolExecutor(len(engines)) as pool:
        jobs = [pool.submit(run, engine, args.run) for engine in engines]
        for job in jobs:
            job.result()


if __name__ == "__main__":
    main()
