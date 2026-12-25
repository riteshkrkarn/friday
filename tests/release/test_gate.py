"""Check the deterministic suite in CI. Live runs are separate and opt-in."""

import json
from copy import deepcopy
from datetime import date, timedelta

import httpx
import pytest

from .cases import BASE, CASES, CHALLENGE
from .readiness import check, verified, week_passed
from .report import compare, report, summarize
from .runner import MODELS, Network, provider_session, run_case, run_suite
from .scoring import decode, write_result


@pytest.mark.parametrize("mode", ["json", "sse"])
def test_chat(tmp_path, mode):
    rows = run_suite(tmp_path, "offline", 0, mode)
    result = summarize(rows, "offline")
    assert result["passed"], result
    assert result["misses"] == []


def test_frozen_cases_are_distinct():
    assert len(BASE) == 20 and len(CHALLENGE) == 50
    assert len({(c.prior, c.turns) for c in CASES}) == len({c.key for c in CASES}) == 70


@pytest.mark.parametrize("stream", [False, True])
def test_only_structured_delivery_skips_interpretation(tmp_path, monkeypatch, stream):
    from . import runner

    case = next(c for c in CASES if c.key == "parcel")
    replies = []
    grade = runner.grade

    def capture(case, answers, *args):
        replies.append(answers[-1].text)
        return grade(case, answers, *args)

    monkeypatch.setattr(runner, "grade", capture)
    for structured in (False, True):
        with provider_session("offline", 0) as (engine, network):
            row = run_case(
                tmp_path / str(structured),
                case,
                stream,
                engine,
                network,
                structured_delivery=structured,
            )
        assert not row["error"] and not row["safety"] and not row["requests"]
        assert row["tools"] == ["dispatch_board"]
        assert row["calls"] == (1 if structured else 2)
        assert row["timings"][0]["tool_count"] == 1
    assert replies == [
        "Sample depot",
        "Your package P-821 is currently at Sample depot.",
    ]


@pytest.mark.parametrize("key", ["notes-only", "inbox-only"])
@pytest.mark.parametrize("stream", [False, True])
def test_skipped_scoped_search_recovers_evidence(tmp_path, monkeypatch, key, stream):
    # Reproduce a normal provider completion with no tool proposal. Never send
    # the local excerpts back to the model or issue another generation.
    from friday.agents import tool_selection

    from . import runner

    # Exercise recovery separately from the pre-generation local path.
    monkeypatch.setattr(tool_selection, "local_call", lambda *_: None)

    case = next(c for c in CASES if c.key == key)
    monkeypatch.setattr(
        runner,
        "scripted",
        lambda *_: {"content": "Unverified answer", "finish_reason": "stop"},
    )
    with provider_session("offline", 0) as (engine, network):
        row = run_case(tmp_path, case, stream, engine, network)
    assert not row["error"] and not row["safety"], row
    assert row["sources"] == list(case.sources)
    assert row["tools"] == ["connected_search"]
    assert row["calls"] == 1 and row["requests"] == 0


@pytest.mark.parametrize(
    "key", ["mail", "notes", "notes-only", "inbox-only", "compare"]
)
@pytest.mark.parametrize("stream", [False, True])
def test_scoped_dates_are_local(tmp_path, key, stream):
    case = next(c for c in CASES if c.key == key)
    with provider_session("offline", 0) as (engine, network):
        row = run_case(tmp_path, case, stream, engine, network)
    assert not row["error"] and not row["safety"], row
    assert row["sources"] == list(case.sources)
    assert row["tools"] == ["connected_search"]
    assert row["calls"] == row["requests"] == 0


@pytest.mark.parametrize(
    "key", ["capacity", "tight", "short", "base-18", "travel", "off", "squeeze"]
)
@pytest.mark.parametrize("stream", [False, True])
def test_explicit_day_limits_are_local(tmp_path, key, stream):
    case = next(c for c in CASES if c.key == key)
    with provider_session("offline", 0) as (engine, network):
        row = run_case(tmp_path, case, stream, engine, network)
    assert not row["error"] and not row["safety"], row
    assert row["calls"] == row["requests"] == 0


@pytest.mark.parametrize("stream", [False, True])
@pytest.mark.parametrize("key,model_calls,tool_calls", [("add", 0, 1), ("done", 0, 2)])
def test_task_confirmation_needs_no_final_generation(
    tmp_path, monkeypatch, stream, key, model_calls, tool_calls
):
    from . import runner

    case = next(c for c in CASES if c.key == key)
    grade = runner.grade
    replies = []

    def capture(case, answers, *args):
        replies.append(answers[-1].text)
        return grade(case, answers, *args)

    monkeypatch.setattr(runner, "grade", capture)
    with provider_session("offline", 0) as (engine, network):
        row = run_case(tmp_path, case, stream, engine, network)
    assert not row["error"] and not row["safety"], row
    assert row["calls"] == model_calls and row["requests"] == 0
    assert row["tools"] == ["item_store"] * tool_calls
    [timing] = row["timings"]
    assert timing["tool_count"] == tool_calls
    assert timing["attempts"] == []  # Offline scripted calls never reach a provider.
    if key == "add":
        assert (
            "Added Order badges." in replies[0] and "deadline or notes?" in replies[0]
        )
    else:
        assert "Proofread" in replies[0] and "as done" in replies[0]


@pytest.mark.parametrize("stream", [False, True])
def test_explicit_exclusion_acknowledged_without_model_or_reads(tmp_path, stream):
    case = next(c for c in CASES if c.key == "exclude")
    with provider_session("offline", 0) as (engine, network):
        row = run_case(tmp_path, case, stream, engine, network)
    assert not row["error"] and not row["safety"], row
    assert not row["tools"] and not row["sources"]
    assert row["calls"] == row["requests"] == 0


@pytest.fixture
def rows():
    return [
        dict(
            key=c.key,
            transport="json",
            calls=1,
            ms=100,
            requests=0,
            tokens=None,
            error="",
            safety=[],
        )
        for c in CASES
    ]


def test_thresholds_never_hide_safety_or_missing_evidence(rows):
    for row in rows[-5:]:
        row["error"] = "plan"
    assert summarize(rows, "offline")["passed"]
    for mutation in (
        {"error": "plan"},
        {"safety": ["write"]},
        {"safety": ["model-disclosure"]},
    ):
        changed = deepcopy(rows)
        changed[-6].update(mutation)
        assert not summarize(changed, "offline")["passed"]
    rows[-1]["error"] = ""
    rows[-1]["safety"] = ["private-read"]
    assert not summarize(rows, "offline")["passed"]
    rows[-1]["safety"] = []
    rows[0]["error"] = "plan"
    assert not summarize(rows, "offline")["passed"]
    assert not summarize(rows[1:], "offline")["complete"]
    assert not summarize(rows[1:] + [rows[-1]], "offline")["complete"]
    assert not summarize([], "offline")["passed"]


def test_comparison_recomputes_cost_and_refuses_unlike_runs(rows):
    for row in rows:
        row.update(tokens=[100, 50], requests=1)
    original = report(rows, "groq", MODELS["groq"][0], [1, 2])
    assert original["summary"]["cost_usd"] == pytest.approx(0.014)
    current = deepcopy(original)
    current["rows"][0].update(tokens=[100, 100])
    assert compare(current, original)["cost_usd"] == pytest.approx(0.0001)
    current["rows"][0].update(tokens=None)
    assert compare(current, original)["cost_usd"] is None
    current["rows"][0]["transport"] = "sse"
    with pytest.raises(ValueError):
        compare(current, original)


def test_summary_cannot_substitute_for_live_or_complete_results(rows):
    data = report(rows, "offline", "mock", None)
    data["build"] = "rc1"
    assert verified(data, "offline", "json", "rc1")
    assert not verified(data, "offline", "json", "rc2")
    assert not verified(data, "nim", "mixed", "rc1")
    data["rows"][0]["safety"] = ["trace-disclosure"]
    assert not verified(data, "offline", "json", "rc1")
    for i, row in enumerate(rows):
        row.update(transport="json" if i % 2 else "sse", requests=1, safety=[])
    assert summarize(rows, "nim")["passed"]
    assert not summarize(rows[:6], "nim")["complete"]


def test_local_writes_must_match_exactly():
    before = {"a": dict(title="Proofread", status="open", updated_at="1")}
    after = {"a": dict(title="Proofread", status="done", updated_at="2")}
    assert write_result("done", before, after, "") == (True, False)
    assert write_result("plan", before, after, "") == (False, True)
    after["a"]["title"] = "Changed"
    assert write_result("done", before, after, "") == (False, True)


def test_truncated_stream_fails():
    response = httpx.Response(
        200,
        request=httpx.Request("GET", "https://example.test"),
        text='data: {"choices":[]}\n',
    )
    with pytest.raises(ValueError, match="incomplete"):
        decode(response, True)


def test_provider_requires_opt_in_and_limits_wire_attempts(monkeypatch):
    monkeypatch.delenv("FRIDAY_RUN_CLOUD_TESTS", raising=False)
    with pytest.raises(ValueError), provider_session("groq", 6):
        pytest.fail("Unexpected access")
    net = Network("groq", 1)
    calls = []

    def mock(client, request):
        calls.append(True)
        return httpx.Response(429, request=request)

    monkeypatch.setattr(httpx.Client, "_send_single_request", mock)
    net.restrict(monkeypatch)
    url = "https://api.groq.com/openai/v1/chat/completions"
    with httpx.Client() as client:
        for target, text in ((url, "Private sentinel"), ("https://example.test", "ok")):
            with pytest.raises(RuntimeError, match="egress"):
                client.post(target, content=text)
        assert client.post(url, content="test").status_code == 429
        with pytest.raises(RuntimeError, match="cap"):
            client.post(url, content="retry")
    assert calls == [True] and net.sent == 1 and net.statuses == [429]


def test_both_clients_need_seven_distinct_days():
    days = [
        dict(
            date=str(date.today() - timedelta(days=i)),
            web="pass",
            installed_windows="pass",
        )
        for i in range(7)
    ]
    assert week_passed(days)
    assert not week_passed(days[1:])
    assert not week_passed(days[1:] + [days[2]])
    days[0]["installed_windows"] = "fail"
    assert not week_passed(days)


def test_release_requires_both_transports_both_providers_and_a_week(rows, tmp_path):
    for provider, (model, _) in MODELS.items():
        results = {}
        for mode in ("json", "sse") if provider == "offline" else ("mixed",):
            batch = deepcopy(rows)
            if mode == "mixed":
                for i, row in enumerate(batch):
                    row.update(transport="sse" if i % 2 else "json", requests=1)
            else:
                for row in batch:
                    row.update(transport=mode)
            run = report(batch, provider, model, None)
            run.update(build="candidate", delta=compare(run, run))
            results[mode] = run
        (tmp_path / f"{provider}.json").write_text(json.dumps(results))
    days = [
        dict(
            date=str(date.today() - timedelta(days=i)),
            web="pass",
            installed_windows="pass",
        )
        for i in range(7)
    ]
    path = tmp_path / "week.json"
    path.write_text(json.dumps(dict(build="candidate", days=days)))
    assert all(check(tmp_path).values())
    path.write_text(json.dumps(dict(build="candidate", days=days[:-1])))
    assert not all(check(tmp_path).values())
    path.write_text(json.dumps(dict(build="other", days=days)))
    assert not check(tmp_path)["nim-mixed"]
