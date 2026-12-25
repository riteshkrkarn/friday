"""Invariants for the offline before/after benchmark and budget boundaries."""

from unittest.mock import MagicMock

import pytest

from friday.agents.evidence import excerpts
from friday.agents.native_openhands import NativeOpenHandsAgent
from friday.core import ai_metering as meter
from friday.core.types import Message, Role
from friday.engine.multi import MultiEngine
from friday.engine.quotas import Quotas
from friday.telemetry.ai_usage import UsageMonitor
from tests.release.context_benchmark import benchmark


def test_replay_retains_required_evidence_without_extra_steps():
    with meter.scope(sink=None):
        rows = benchmark()
    assert all(row["required"] == row["retained"] for row in rows), rows
    assert sum(len(row["steps"]) for row in rows) == len(rows) + 2
    # Aggregate ceiling against the same synthetic fixtures at 3fe8367f.
    assert sum(row["estimated_input"] for row in rows) < 32600


@pytest.mark.parametrize("padding", [318, 347, 355, 360, 390])
def test_keep_complete_deadline_across_chunk_boundaries(padding):
    fact = "Applications close on March 10 at 15:00 IST."
    text = "x" * padding + ". " + fact + " " + "context. " * 800
    view = excerpts(text, "When do applications close?", 520)
    assert len(view) <= 520
    assert fact in view


def test_quota_refusal_reroutes_before_any_inference(tmp_path):
    first, second = "groq/openai/gpt-oss-120b", "groq/openai/gpt-oss-20b"
    engine = MagicMock(engine_id="cloud")
    engine.list_models.return_value = [first, second]
    engine.generate.return_value = {"content": "OK"}
    router = MultiEngine(
        [("cloud", engine)], fallbacks=[(first, "cloud"), (second, "cloud")]
    )
    sink = UsageMonitor(None)
    sink.quotas = Quotas(tmp_path / "q", {"groq": {"per_model": True, "tpm": 8000}})
    sink.quotas.reserve("groq", first, 7400)
    request = "Check the deadline. Never apply on my behalf."
    with meter.scope(sink=sink):
        NativeOpenHandsAgent(router, first).run(request)
    engine.generate.assert_called_once()
    assert engine.generate.call_args.kwargs["model"] == second
    assert engine.generate.call_args.args[0][-1].text == request
    assert sink.quotas.token_headroom("groq", first) == 600


def test_pressure_never_erases_an_action_receipt_or_trims_a_redacted_turn():
    agent = NativeOpenHandsAgent(MagicMock(), "mock")
    prior = Message(Role.USER, "Question " + "exact conditions " * 800)
    receipt = Message(Role.TOOL, "action " * 2000 + "failed", name="item_store")
    messages = [prior, Message(Role.USER, "[REDACTED]"), receipt]
    assert (
        agent._truncate_if_needed(
            list(messages), 64, protected_user_text="Question", model="groq/model"
        )
        == messages
    )
