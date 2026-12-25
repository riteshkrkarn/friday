import json
from unittest.mock import MagicMock

from friday.agents._stubs import AgentContext
from friday.agents.native_openhands import NativeOpenHandsAgent
from friday.core import ai_metering as meter
from friday.core.types import Message, Role
from friday.telemetry.ai_usage import UsageMonitor


def test_compression_counts_stay_local_and_expire_with_attempts(tmp_path):
    exporter = MagicMock()
    sink = UsageMonitor(tmp_path / "metadata.db", exporter)
    assert sink.compression() == [] and not sink.path.exists()
    model = "groq/openai/gpt-oss-120b"
    context = AgentContext()
    context.conversation.add(Message(Role.USER, "Keep this private."))
    context.conversation.add(
        Message(Role.ASSISTANT, "Internal memo.\n" * 600 + "Contact Alex by May 3.")
    )

    def send(messages, **kwargs):
        with meter.Attempt("groq", "openai/gpt-oss-120b") as attempt:
            attempt.prepare({"messages": [{"role": "user", "content": "private"}]})
        return {"content": "Reply."}

    engine = MagicMock(engine_id="mock")
    engine.generate.side_effect = send
    with meter.scope(sink=sink):
        NativeOpenHandsAgent(engine, model).run("What was the contact?", context)
        send([])
        with meter.measuring_prompts():
            meter.prompt_sizes(200, 100, 2)
            meter.Attempt("groq", "failed").finish(RuntimeError("offline"))
    rows = sink.compression()
    assert len(rows) == 1 and rows[0]["steps"] == 1
    assert rows[0]["original"] > rows[0]["optimized"] > 0
    assert "compression" not in str(exporter.put.call_args_list)
    assert "Internal memo" not in json.dumps(sink.status())
    assert "private" not in json.dumps(sink.status())
    with sink.db:
        sink.db.execute("UPDATE ai_attempts SET at=at-86401")
    assert sink.compression() == []
    sink.clear_local()
    sink.close()
    assert UsageMonitor(None).compression() is None
