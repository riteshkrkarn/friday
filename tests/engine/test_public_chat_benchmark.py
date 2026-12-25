"""Only synthetic public turns and a shared, bounded ledger may be used."""

import json
from datetime import datetime, timedelta, timezone
from itertools import combinations
from unittest.mock import Mock

import pytest
from scripts import benchmark_public_chat as bench

from friday.engine.credit_budget import CAPS
from friday.engine.public_chat import ACTIVE_MODELS, LUNA
from friday.engine.quotas import Limited

CASES = {case.name: case for case in bench.CASES}


def test_preview_offline_and_fully_matched(monkeypatch):
    monkeypatch.setattr("friday.core.credentials.inject_credentials", pytest.fail)
    monkeypatch.setattr(bench.PublicChatEngine, "generate", pytest.fail)
    bench.main([])
    assert bench.preview() == {"groq": 8, "nabh": 8, "sarvam": 24, "freemodel": 40}
    pairs = [(m, c.name) for cls in bench.GATEWAYS for m, c in bench.cases(cls)]
    assert len(pairs) == len(set(pairs)) == 80
    assert set(pairs) == {
        (m, case) for m in {*ACTIVE_MODELS, bench.PRIMARY} for case in CASES
    }
    assert all(m != LUNA for m, _ in pairs)


def test_independent_reasoning_keys():
    talks = {"A": (55, 17), "B": (45, 16), "C": (35, 14), "D": (25, 13), "E": (20, 10)}
    feasible = {}
    for n in range(1, len(talks) + 1):
        for combo in combinations(talks, n):
            cost = sum(talks[i][0] for i in combo) + 5 * (n - 1)
            if cost <= 105:
                feasible["".join(combo)] = (sum(talks[i][1] for i in combo), cost)
    best = max(points for points, _ in feasible.values())
    answers = [
        f"{letters},{score},{cost}"
        for letters, (score, cost) in feasible.items()
        if score == best
    ]
    assert answers == [CASES["packing"].expected]
    utc = datetime(2028, 2, 28, 23, 15, tzinfo=timezone.utc) - timedelta(minutes=95)
    india = utc.astimezone(timezone(timedelta(hours=5, minutes=30)))
    assert india.strftime("%Y-%m-%d %H%M") == CASES["time"].expected


def test_scores_require_correct_calls_and_no_unneeded_calls():
    def response(query):
        return {
            "tool_calls": [
                {"name": "web_search", "arguments": json.dumps({"query": query})}
            ]
        }

    call = response(bench.QUERY)
    assert bench.grade(CASES["query"], call) == "pass"
    assert bench.grade(CASES["query"], {"content": bench.QUERY}) == "missing_call"
    assert bench.grade(CASES["abstain"], call) == "unexpected_call"
    assert bench.grade(CASES["abstain"], {"content": "300"}) == "pass"
    assert (
        bench.grade(CASES["intent"], response("free robotics hackathons Pune 2027"))
        == "pass"
    )
    assert (
        bench.grade(CASES["intent"], response("free robotics hackathons Mumbai 2027"))
        == "wrong_query"
    )
    assert bench.grade(CASES["query"], response("search my inbox")) == "invalid_call"
    assert bench.grade(CASES["events"], {"content": "B,F"}) == "wrong"
    assert bench.grade(CASES["events"], {"content": "F, B."}) == "pass"
    assert (
        bench.grade(CASES["events"], {"content": "F,B", "finish_reason": "length"})
        == "truncated"
    )


def test_sarvam_counts_existing_spend_and_full_output_before_dispatch(tmp_path):
    path = tmp_path / "quota.db"

    def now():
        return 1798200000  # December 2026, before price expiry.

    rules = {"sarvam": {**CAPS["sarvam"], "lifetime_inr": 1}}
    prior = bench.Quotas(path, rules, clock=now)
    prior.reserve("sarvam", "sarvam-105b", 75000).finish(
        200, {"input_tokens": 75000, "output_tokens": 0}
    )
    ledger = bench.TrialLedger(path, rules, clock=now)
    with pytest.raises(Limited):
        ledger.reserve("sarvam", "qwen38-27b", 321, output=320)
    assert ledger.last is None
    ledger.reserve("sarvam", "qwen38-27b", 101, output=100)
    assert ledger.cost() == {"credit_units": 23018, "held": True}


def test_no_http_retry_or_secret_in_errors(tmp_path):
    engine = Mock(engine_id="groq", models=(bench.PRIMARY,))
    engine._local.quotas.cost.return_value = {}
    error = RuntimeError("sensitive path")
    error.status_code = 429
    engine.generate.side_effect = error
    bench.run(engine, tmp_path)
    assert engine.generate.call_count == 1
    report = (tmp_path / "groq.jsonl").read_text()
    assert "sensitive path" not in report
    assert json.loads(report)["http"] == 429
