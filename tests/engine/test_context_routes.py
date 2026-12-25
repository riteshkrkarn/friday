from unittest.mock import MagicMock

import pytest

from friday.agents._stubs import AgentContext
from friday.agents.native_openhands import NativeOpenHandsAgent
from friday.core import ai_metering as meter
from friday.core.types import Message, Role
from friday.engine._base import EngineConnectionError, EngineContextLengthError
from friday.engine.cloudflare import MODEL, CloudflareEngine, NeuronBudget
from friday.engine.context_budget import candidate_plan
from friday.engine.multi import MultiEngine
from friday.engine.quotas import Quotas
from friday.telemetry.ai_usage import UsageMonitor

PRIMARY = "groq/openai/gpt-oss-120b"
SECOND = "groq/openai/gpt-oss-20b"


def test_headroom_counts_holds_headers_and_expiring_windows(tmp_path):
    now = [100.0]
    quotas = Quotas(
        tmp_path / "q",
        {
            "groq": {"per_model": True, "tpm": 8000, "tpd": 9000},
            SECOND: {"tpm": 6000},
        },
        clock=lambda: now[0],
    )
    hold = quotas.reserve("groq", PRIMARY, 3500)
    assert quotas.token_headroom("groq", PRIMARY) == 4500
    assert quotas.token_headroom("groq", SECOND) == 6000
    hold.observe_headers(
        {
            "x-ratelimit-remaining-tokens": "800",
            "x-ratelimit-reset-tokens": "20s",
        }
    )
    hold.finish(200, {"input_tokens": 3000, "output_tokens": 200})
    assert quotas.token_headroom("groq", PRIMARY) == 800
    now[0] += 65
    assert quotas.token_headroom("groq", PRIMARY) == 5800
    now[0] += 86400
    assert quotas.token_headroom("groq", PRIMARY) == 8000


def test_each_candidate_refits_before_send_without_trimming_the_user(tmp_path):
    engine = MagicMock(engine_id="cloud")
    engine.list_models.return_value = [PRIMARY, SECOND]
    router = MultiEngine(
        [("cloud", engine)], fallbacks=[(PRIMARY, "cloud"), (SECOND, "cloud")]
    )
    sink = UsageMonitor(None)
    sink.quotas = Quotas(
        tmp_path / "q",
        {
            "groq": {"per_model": True, "tpm": 8000},
            PRIMARY: {"tpm": 3600},
        },
    )
    ctx = AgentContext()
    ctx.conversation.add(Message(Role.USER, "Preserve the original decision."))
    original = "background " * 1100
    ctx.conversation.add(Message(Role.ASSISTANT, original))
    question = "Explain the plan. Only include public details."
    engine.generate.side_effect = [
        EngineConnectionError("unavailable"),
        {"content": "OK"},
    ]
    with meter.scope(sink=sink):
        NativeOpenHandsAgent(router, PRIMARY, max_tokens=1200).run(question, ctx)
    first, second = engine.generate.call_args_list
    assert first.kwargs["model"] == PRIMARY and second.kwargs["model"] == SECOND
    assert first.args[0][-1].text == second.args[0][-1].text == question
    assert len(first.args[0][-2].text) < len(original)
    assert second.args[0][-2].text == original
    assert ctx.conversation.messages[-1].text == original


def test_local_refusal_never_sends_oversize_input(tmp_path):
    engine = MagicMock(engine_id="cloud")
    sink = UsageMonitor(None)
    sink.quotas = Quotas(tmp_path / "q", {"groq": {"context_window": 2800}})
    with meter.scope(sink=sink), pytest.raises(EngineContextLengthError):
        NativeOpenHandsAgent(engine, PRIMARY).run("Important details " * 2000)
    engine.generate.assert_not_called()


def test_worker_plan_reads_whole_shared_budget_without_reserving(tmp_path):
    engine = CloudflareEngine()
    budget = engine._budget = NeuronBudget(tmp_path / "q", "account", limit=250)
    before = budget.remaining()
    primary = candidate_plan(MODEL, engine, 2048, {})
    small = candidate_plan("cloudflare/openai/gpt-oss-20b", engine, 2048, {})
    assert 0 < primary.target < small.target
    assert budget.remaining() == before
    budget.reserve(engine.build_payload([], MODEL, 0.7, 2048, False, {}))
    assert candidate_plan(MODEL, engine, 2048, {}).target == 0
