"""Offline admission, privacy and routing for prepaid public gateways."""

import json
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient

from friday.core import ai_metering as meter
from friday.core.config import load_config
from friday.core.registry import EngineRegistry
from friday.core.types import Message, Role
from friday.engine import credit_budget
from friday.engine._base import EngineConnectionError
from friday.engine._discovery import _make_engine
from friday.engine.context_budget import plan
from friday.engine.credit_budget import CAPS, DAY, IST
from friday.engine.multi import MultiEngine
from friday.engine.public_chat import (
    ACTIVE_MODELS,
    CONTEXTS,
    FLASH,
    GLM,
    LUNA,
    NABH,
    FreeModelEngine,
    NabhEngine,
    SarvamEngine,
)
from friday.engine.quotas import Limited, Quotas
from friday.engine.vaaya_privacy import mark_public
from friday.server.app import create_app
from friday.server.cloud_router import get_provider
from friday.server.quota_status import quota_snapshot

QUESTION = "Why does it rain?"
MSG = mark_public([Message(Role.USER, QUESTION)], QUESTION)
SARVAM = "sarvam/sarvam-105b"
ASTRA = "freemodel/gpt-6.2-astra"
BODY = dict(
    model="upstream",
    choices=[dict(message=dict(content="Condensation"), finish_reason="stop")],
    usage=dict(prompt_tokens=100, completion_tokens=20, total_tokens=120),
)
URLS = {
    "nabh": "https://api.nabh.cloud/v1/chat/completions",
    "freemodel": "https://freemodel.in/v1/chat/completions",
    "sarvam": "https://api.sarvam.ai/v2/chat/completions",
}


@pytest.fixture
def cfg(tmp_path, monkeypatch):
    # Exercise the configured rates independently of the wall clock.
    monkeypatch.setattr(credit_budget, "INTRO_END", float("inf"))
    for engine in (NabhEngine, FreeModelEngine, SarvamEngine):
        key = engine.engine_id
        EngineRegistry.register_value(key, engine)
        monkeypatch.setenv(key.upper() + "_API_KEY", "synthetic-" + key)
    config = load_config(Path("configs/friday/config.toml"))
    config.intelligence.quota_db = str(tmp_path / "quota.db")
    config.telemetry.db_path = str(tmp_path / "stats.db")
    config.metricai.env_file = ""
    config.metricai.enabled = config.telemetry.enabled = False
    config.capture.enabled = config.reminders.enabled = False
    return config


@pytest.mark.parametrize("provider", CAPS)
def test_allowlist_budgets_and_private_turns(cfg, provider, monkeypatch, respx_mock):
    ai = cfg.intelligence
    engine = _make_engine(provider, cfg)
    models = engine.list_models()
    assert set(models) == {m for m in ACTIVE_MODELS if m.startswith(provider + "/")}
    proxy = MagicMock()
    proxy.list_models.return_value = models
    assert not MultiEngine([("litellm", proxy)]).list_models()
    assert not type(engine)().health()
    for model in models:
        assert get_provider(model) == provider
        assert plan(model, 1024).window == CONTEXTS[model]
        with pytest.raises(ValueError):
            engine.generate([Message(Role.USER, "Search my email")], model=model)
        with meter.background(), pytest.raises(ValueError):
            engine.generate(MSG, model=model)
    with pytest.raises(EngineConnectionError):
        engine.generate(MSG, model=provider + "/paid")
    with pytest.raises(EngineConnectionError):
        engine.generate(MSG, model=LUNA)
    assert not respx_mock.calls
    for field, ceiling in CAPS[provider].items():
        ai.provider_limits[provider][field] = 0
        assert not _make_engine(provider, cfg).health()
        ai.provider_limits[provider][field] = ceiling + 1
        with pytest.raises(ValueError):
            _make_engine(provider, cfg)
        ai.provider_limits[provider][field] = ceiling
    monkeypatch.delenv(provider.upper() + "_API_KEY")
    assert not _make_engine(provider, cfg).health()


@pytest.mark.parametrize(
    ("model", "expected"),
    [
        (NABH, 0.01),
        (SARVAM, 0.0015),
        (FLASH, 120),
        (ASTRA, 800),
        ("sarvam/qwen38-27b", 0.0064),
        ("sarvam/deepseekv4.1-flash-1214", 0.0025),
    ],
)
def test_projection_and_usage(cfg, model, expected, respx_mock):
    provider, model_id = model.split("/", 1)
    engine = _make_engine(provider, cfg)
    route = respx_mock.post(URLS[provider]).respond(200, json=BODY)
    messages = mark_public(
        [Message(Role.SYSTEM, "secret-system"), Message(Role.USER, QUESTION)],
        QUESTION,
        web=True,
    )
    result = engine.generate(messages, model=model, n=10, tools=[{"secret-tool": True}])
    assert result["model"] == model
    request = route.calls.last.request
    assert request.headers["authorization"] == "Bearer synthetic-" + provider
    payload = json.loads(request.content)
    assert payload["model"] == model_id and "n" not in payload
    assert b"secret-" not in request.content
    assert payload["tools"][0]["function"]["name"] == "web_search"
    data = quota_snapshot(engine._local.quotas, cfg.intelligence, engine)[provider]
    assert data["budget"]["models"] == {model: expected}
    assert data["budget"]["held"] == 0
    assert data["shared"]["rpm"]["used"] == 1
    assert "synthetic-" not in json.dumps(data)


def test_introductory_rates_expire_without_removing_qwen(cfg, monkeypatch, respx_mock):
    cutoff = datetime(2027, 1, 1, tzinfo=IST).timestamp()
    monkeypatch.setattr(credit_budget, "INTRO_END", cutoff)
    engine = _make_engine("sarvam", cfg)
    ledger = engine._local.quotas
    ledger.clock = lambda: cutoff - 1
    assert engine.can_serve(SARVAM)
    ledger.clock = lambda: cutoff
    assert engine.list_models() == ["sarvam/qwen38-27b"]
    with pytest.raises(EngineConnectionError):
        engine.generate(MSG, model=SARVAM)
    with pytest.raises(Limited):
        ledger.reserve("sarvam", SARVAM, 1)
    data = quota_snapshot(ledger, cfg.intelligence, engine)["sarvam"]
    assert sum(row["role"] == "Pricing expired" for row in data["models"]) == 2
    assert not respx_mock.calls


def test_freemodel_plan_header_is_independent_of_tpm(cfg, respx_mock):
    engine = _make_engine("freemodel", cfg)
    ledger = engine._local.quotas
    now = 1000000
    ledger.clock = lambda: now
    route = respx_mock.post(URLS["freemodel"]).respond(
        200, json=BODY, headers={"X-RateLimit-Remaining-Tokens": "60"}
    )
    engine.generate(MSG, model=FLASH)
    state = quota_snapshot(ledger, cfg.intelligence, engine)["freemodel"]
    assert state["budget"]["remaining"] == 60
    assert state["shared"]["tpm"]["remaining"] == 400000 - 120
    with pytest.raises(Limited):
        engine.generate(MSG, model=GLM)
    assert route.call_count == 1
    now += 3600
    assert (
        quota_snapshot(ledger, cfg.intelligence, engine)["freemodel"]["budget"][
            "remaining"
        ]
        == 1000000 - 120
    )


def test_sarvam_lifetime_is_atomic_across_models_and_restarts(cfg):
    ai = cfg.intelligence
    now = 1000000

    def ledger():
        return Quotas(ai.quota_db, ai.provider_limits, clock=lambda: now)

    def reserve(_):
        try:
            return ledger().reserve("sarvam", SARVAM, 1000000, output=1000000)
        except Limited:
            return None

    with ThreadPoolExecutor(6) as pool:
        holds = list(filter(None, pool.map(reserve, range(6))))
    assert len(holds) == 4
    holds[0].finish(400, {})
    holds[1].finish(200, {})  # Missing usage keeps the prior hold.
    reserve(0).finish(200, {"input_tokens": 0, "output_tokens": 1000000})
    now += 400 * DAY
    refreshed = ledger()
    with pytest.raises(Limited):
        refreshed.reserve("sarvam", "sarvam/qwen38-27b", 1)
    state = quota_snapshot(refreshed, ai, None)["sarvam"]["budget"]
    assert state["remaining"] == 0 and state["held"] == 75
    assert state["reset_at"] is None


def test_freemodel_shared_concurrency_and_rolling_window(cfg):
    ai = cfg.intelligence
    now = 1000000
    ai.provider_limits["freemodel"]["plan_tokens"] = 1000
    ledger = Quotas(ai.quota_db, ai.provider_limits, clock=lambda: now)
    calls = [ledger.reserve("freemodel", m, 100) for m in (FLASH, GLM, FLASH)]
    with pytest.raises(Limited):
        ledger.reserve("freemodel", GLM, 1)
    calls[0].finish(200, {"input_tokens": 100, "output_tokens": 0})
    ledger.reserve("freemodel", ASTRA, 35, output=35)
    now += 29 * DAY
    with pytest.raises(Limited) as error:
        ledger.reserve("freemodel", FLASH, 1)
    assert error.value.retry_seconds == DAY
    now += DAY
    ledger.reserve("freemodel", GLM, 10)
    data = quota_snapshot(ledger, ai, None)["freemodel"]
    assert data["budget"]["remaining"] == 990
    assert data["budget"]["reset_at"] == now + 30 * DAY
    assert {m["id"] for m in data["models"] if m["role"] == "Maintenance"} == {LUNA}


def test_nabh_lower_wallet_balance_month_boundary_and_rpm(cfg, respx_mock):
    engine = _make_engine("nabh", cfg)
    ledger = engine._local.quotas
    now = datetime(2026, 2, 1, tzinfo=IST).timestamp() - 1
    ledger.clock = lambda: now
    route = respx_mock.post(URLS["nabh"]).respond(
        200, json={**BODY, "cost_inr": "0.02", "balance_inr": "0.00"}
    )
    engine.generate(MSG, model=NABH)
    with pytest.raises(Limited):
        engine.generate(MSG, model=NABH)
    assert route.call_count == 1
    state = quota_snapshot(ledger, cfg.intelligence, engine)["nabh"]["budget"]
    assert state["remaining"] == 0 and state["used"] == 0.02
    assert state["reset_at"] == now + 1
    now += 1
    for _ in range(4):
        ledger.reserve("nabh", NABH, 100)
    with pytest.raises(Limited):
        ledger.reserve("nabh", NABH, 100)
    state = quota_snapshot(ledger, cfg.intelligence, engine)["nabh"]["budget"]
    assert state["remaining"] == 49.96


@pytest.fixture
def router(cfg):
    ai = cfg.intelligence
    primary = ai.default_model
    groq = MagicMock()
    groq.list_models.return_value = [primary]
    groq.can_serve.side_effect = lambda name: name == primary
    groq.generate.side_effect = Limited(60)
    engines = [(p, _make_engine(p, cfg)) for p in CAPS]
    fallbacks = [(e.model, e.engine) for e in ai.fallbacks]
    assert [m for m, p in fallbacks if p in CAPS] == [FLASH, NABH]
    # A mistaken fallback setting must never spend Sarvam automatically.
    return MultiEngine(
        [("cloud", groq), *engines], fallbacks=[*fallbacks, (SARVAM, "sarvam")]
    )


def test_public_overflow_skips_exhausted_accounts_and_never_sarvam(
    cfg, router, respx_mock
):
    primary = cfg.intelligence.default_model
    free = respx_mock.post(URLS["freemodel"]).respond(
        200, json=BODY, headers={"X-RateLimit-Remaining-Tokens": "0"}
    )
    nabh = respx_mock.post(URLS["nabh"]).respond(200, json={**BODY, "balance_inr": 0})
    assert router.generate(MSG, model=primary)["model"] == FLASH
    assert not nabh.called
    assert router.generate(MSG, model=primary)["model"] == NABH
    with pytest.raises(Limited):
        router.generate(MSG, model=primary)
    assert nabh.call_count == free.call_count == 1
    assert SARVAM not in [name for name, _ in router._routes(primary, public=True)]
    for options in ({"public": False}, {"public": True, "background": True}):
        assert [name for name, _ in router._routes(primary, **options)] == [primary]


def test_picker_explicit_chat_maintenance_and_privacy(cfg, router, respx_mock):
    route = respx_mock.post(URLS["sarvam"]).respond(200, json=BODY)
    with TestClient(
        create_app(router, cfg.intelligence.default_model, config=cfg)
    ) as client:
        models = client.get("/v1/models").json()["data"]
        assert {m["id"] for m in models if m["owned_by"] in CAPS} == ACTIVE_MODELS
        body = dict(model=SARVAM, messages=[dict(role="user", content=QUESTION)])
        response = client.post("/v1/chat/completions", json=body)
        assert response.status_code == 200 and "Condensation" in response.text
        for model in (NABH, SARVAM, FLASH):
            for extra in (
                {"project_id": "secret"},
                {
                    "messages": [
                        {"role": "user", "content": "Search my email for hackathons"}
                    ]
                },
            ):
                response = client.post(
                    "/v1/chat/completions", json={**body, "model": model, **extra}
                )
                assert response.status_code == 400
        response = client.post("/v1/chat/completions", json={**body, "model": LUNA})
        assert response.status_code == 503
    assert route.call_count == 1
