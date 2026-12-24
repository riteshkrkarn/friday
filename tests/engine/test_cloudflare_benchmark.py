"""The comparison must be offline by default and use the shared ledger when live."""

import json
from unittest.mock import Mock

import pytest
from scripts import benchmark_cloudflare as bench

from friday.engine.cloudflare import CloudflareEngine
from friday.engine.cloudflare_models import CHAT_MODELS
from friday.engine.quotas import Limited


def test_preview_does_not_require_credentials_or_inference(monkeypatch, capsys):
    monkeypatch.setattr("friday.core.credentials.inject_credentials", pytest.fail)
    monkeypatch.setattr(CloudflareEngine, "generate", pytest.fail)
    bench.main([])
    preview = json.loads(capsys.readouterr().out)
    assert preview["mode"] == "preview"
    assert preview["requests"] == len(CHAT_MODELS) * len(bench.CASES)
    assert 0 < preview["total_reservation"] < 8_000
    assert {(r["case"], r["model"]) for r in preview["cases"]} == {
        (case, model) for case in bench.CASES for model in CHAT_MODELS
    }


def test_run_uses_configured_engine_and_checks_answers(monkeypatch, capsys):
    cfg = object()
    monkeypatch.setattr("friday.core.credentials.inject_credentials", lambda: None)
    monkeypatch.setattr("friday.core.config.load_config", lambda: cfg)

    def answer(messages, **kwargs):
        assert kwargs == {
            "model": kwargs["model"],
            "max_tokens": bench.MAX_TOKENS,
            "temperature": 0,
        }
        expected = next(
            value for turns, value in bench.CASES.values() if turns == messages
        )
        return {"content": json.dumps(expected), "usage": {"neurons": 1.25}}

    engine = Mock(spec=CloudflareEngine)
    engine.generate.side_effect = answer
    factory = Mock(return_value=engine)
    monkeypatch.setattr("friday.engine._discovery._make_engine", factory)
    bench.main(["--run"])
    factory.assert_called_once_with("cloudflare", cfg)
    results = json.loads(capsys.readouterr().out)
    assert results["mode"] == "live"
    assert engine.generate.call_count == len(bench.CASES) * len(CHAT_MODELS)
    assert {c.kwargs["model"] for c in engine.generate.call_args_list} == set(
        CHAT_MODELS
    )
    assert all(r["status"] == "pass" and r["neurons"] == 1.25 for r in results["cases"])


@pytest.mark.parametrize(
    "reply, status",
    [
        (Limited(90), "budget_skipped"),
        (RuntimeError("sensitive provider URL"), "error"),
        ({"content": "bad"}, "invalid_json"),
        ({"content": "{}", "finish_reason": "length"}, "truncated"),
        ({"content": "{}"}, "wrong"),
    ],
)
def test_failed_cases_are_reported_without_retry_or_private_details(reply, status):
    engine = Mock()
    if isinstance(reply, Exception):
        engine.generate.side_effect = reply
    else:
        engine.generate.return_value = {**reply, "usage": {}}
    row = bench.measure(engine, next(bench.plan()))
    assert row["status"] == status
    assert "sensitive" not in json.dumps(row)
    engine.generate.assert_called_once()
