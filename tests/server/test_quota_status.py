"""Offline quota dashboard. No discovery, telemetry or provider keys required."""

import json
import sqlite3
from pathlib import Path
from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient

from friday.core.config import load_config
from friday.engine.cloudflare import WIRE_MODEL, NeuronBudget
from friday.engine.multi import MultiEngine
from friday.engine.quotas import Quotas
from friday.server.app import create_app
from friday.server.quota_status import quota_snapshot

ACCOUNT = "ab" * 16
GROQ = "groq/openai/gpt-oss-120b"
NIM = "nvidia/nemotron-3.5-super-vl-120b-a12b"


@pytest.fixture
def profile(tmp_path, monkeypatch):
    monkeypatch.setenv("CLOUDFLARE_ACCOUNT_ID", ACCOUNT)
    monkeypatch.setenv("FRIDAY_METRICAI_ENABLED", "false")
    cfg = load_config(Path("configs/friday/config.toml"))
    cfg.metricai.env_file = ""
    cfg.metricai.enabled = cfg.telemetry.enabled = False
    cfg.capture.enabled = cfg.reminders.enabled = False
    ai = cfg.intelligence
    ai.quota_db = str(tmp_path / "db.sqlite")
    ai.provider_limits["groq"]["account"] = "private-account"
    clock = Mock(return_value=100_000)
    return cfg, Quotas(ai.quota_db, ai.provider_limits, clock)


def test_api_without_telemetry_is_read_only_and_uses_cached_catalog(profile):
    cfg, quota = profile
    nim = Mock()
    nim.list_models.return_value = [NIM, "other/idle", "nvapi-SECRET"]
    router = MultiEngine([("nim", nim)])
    app = create_app(router, GROQ, config=cfg, api_key="test-key")
    with TestClient(app) as client:
        assert client.get("/v1/quotas").status_code in (401, 403)
        auth = {"Authorization": "Bearer test-key"}
        response = client.get("/v1/quotas", headers=auth)
        assert response.status_code == 200
        assert response.headers["cache-control"] == "no-store"
        data = response.json()
        assert len(data["groq"]["models"]) == 4
        assert data["groq"]["models"][0]["role"] == "Primary"
        assert data["groq"]["models"][-1]["metrics"]["tpm"]["limit"] == 6000
        assert len(data["cloudflare"]["models"]) == 14
        assert any(m["id"] == "other/idle" for m in data["nvidia"]["models"])
        for secret in ("private-account", "nvapi-SECRET", ACCOUNT, "test-key"):
            assert secret not in response.text
        assert not quota.path.exists()
        nim.list_models.assert_called_once()
        # A database failure must never look like a fresh allowance.
        quota.path.write_bytes(b"bad database file" * 50)
        failed = client.get("/v1/quotas", headers=auth)
        assert failed.status_code == 503 and "db.sqlite" not in failed.text


def test_rolling_usage_provider_forecasts_and_expiry(profile):
    cfg, quota = profile
    first = quota.reserve("groq", GROQ, 2000)
    first.observe_headers(
        {
            "x-ratelimit-remaining-requests": "40",
            "x-ratelimit-reset-requests": "14h24m",
            "x-ratelimit-remaining-tokens": "5990",
            "x-ratelimit-reset-tokens": "30s",
        }
    )
    first.finish(200, {"input_tokens": 55, "output_tokens": 15}, cached=20)
    quota.clock.return_value += 10
    quota.reserve("groq", GROQ, 200)
    quota.reserve("groq", "other/model", 300)
    other = Quotas(quota.path, {"groq": {"account": "other"}}, quota.clock)
    other.reserve("groq", GROQ, 1)

    def metrics():
        return quota_snapshot(quota, cfg.intelligence, None)["groq"]["models"][0][
            "metrics"
        ]

    m = metrics()
    assert m["rpd"]["remaining"] == 39 and m["rpd"]["used"] == 2
    assert m["rpd"]["provider_reset_at"] == 151840
    assert m["tpm"]["remaining"] == 5790
    assert m["tpm"]["used"] == 250 and m["tpd"]["remaining"] == 199750
    assert m["rpm"]["next_at"] == 100060 and m["rpm"]["reset_at"] == 100070
    quota.clock.return_value += 50
    assert metrics()["tpm"]["remaining"] == 7800
    quota.clock.return_value += 86400
    assert metrics()["rpd"]["remaining"] == 100
    with sqlite3.connect(quota.path) as db:
        assert db.execute("SELECT count(*) FROM reservations").fetchone()[0] == 4


def test_unknown_nim_limits_and_distinct_cooldowns(profile):
    cfg, q = profile
    q.reserve("nvidia", NIM, 50).finish(429, {}, delay=90)
    r = q.reserve("groq", GROQ, 1)
    r.observe_headers(
        {
            "x-ratelimit-remaining-tokens": "0",
            "x-ratelimit-reset-tokens": "30s",
        }
    )
    r.finish(429, {})
    data = quota_snapshot(q, cfg.intelligence, None)
    assert data["nvidia"]["cooldown_until"] == 100090
    assert data["nvidia"]["models"][0]["metrics"]["rpd"]["remaining"] is None
    primary, second = data["groq"]["models"][:2]
    assert primary["cooldown_until"] == 100030
    assert primary["metrics"]["tpm"]["remaining"] == 0
    assert second["cooldown_until"] is None
    assert second["metrics"]["tpm"]["remaining"] == 8000
    q.clock.return_value += 90
    assert quota_snapshot(q, cfg.intelligence, None)["nvidia"]["cooldown_until"] is None


def test_shared_groq_and_nim_headers_are_never_multiplied(profile):
    cfg, q = profile
    q.limits["groq"]["per_model"] = False
    q = Quotas(q.path, q.limits, q.clock)
    for model in (GROQ, "another"):
        q.reserve("groq", model, 500)
    r = q.reserve("nvidia", NIM, 1)
    r.observe_headers(
        {
            "x-ratelimit-remaining-requests": "3",
            "x-ratelimit-reset-requests": "5s",
        }
    )
    r.finish(200, {})
    data = quota_snapshot(q, cfg.intelligence, None)
    assert data["groq"]["shared"]["rpd"]["remaining"] == 98
    assert data["groq"]["models"][0]["metrics"]["rpd"]["remaining"] is None
    assert data["nvidia"]["shared"]["requests"] == {"remaining": 3, "reset_at": 100005}


def test_workers_shared_neurons_attribution_holds_and_midnight(profile):
    cfg, q = profile
    budget = NeuronBudget(q.path, ACCOUNT, clock=q.clock)
    request = {"model": WIRE_MODEL, "messages": [], "max_tokens": 100}
    with q.transaction() as db:
        db.execute(
            "CREATE TABLE cloudflare_neurons(account TEXT, day INTEGER,"
            " used INTEGER, PRIMARY KEY(account,day))"
        )
        db.execute(
            "INSERT INTO cloudflare_neurons VALUES(?,1,10000000)", (budget.account,)
        )
    budget.settle(budget.reserve(request), {"neurons": 12.345})
    hold = budget.reserve(dict(request, model="@cf/openai/gpt-oss-20b"))
    NeuronBudget(q.path, "other", clock=q.clock).reserve(request)

    def workers():
        return quota_snapshot(q, cfg.intelligence, None)["cloudflare"]

    data = workers()
    assert data["shared"]["unattributed"] == 10
    assert data["shared"]["reset_at"] == 172800
    assert data["models"][0]["used"] == 12.345
    assert data["models"][1]["held"] > 0 and data["models"][1]["requests"] == 1
    assert data["shared"]["remaining"] == pytest.approx(
        8000 - 22.345 - data["models"][1]["held"]
    )
    budget.settle(hold, {"neurons": 1.5})
    assert workers()["shared"]["remaining"] == 7976.155
    assert budget.account not in json.dumps(data)
    q.clock.return_value = 172800
    assert workers()["shared"]["remaining"] == 8000
    assert workers()["models"][1]["requests"] == 0
