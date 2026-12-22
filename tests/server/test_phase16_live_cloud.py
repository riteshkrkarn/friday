"""Opt-in. Interpret four invented requests, without tools or account records."""

import os

import httpx
import pytest

from openjarvis.agents.native_openhands import NativeOpenHandsAgent
from openjarvis.agents.specialists.budget import specialist_budget
from openjarvis.agents.specialists.connected_intent import candidate, model_workflow
from openjarvis.engine.cloud import CloudEngine
from openjarvis.engine.nim import NIMEngine

pytestmark = pytest.mark.skipif(
    os.getenv("FRIDAY_RUN_CLOUD_TESTS") != "1", reason="consumes provider quota"
)


@pytest.mark.parametrize(
    "text,sources,topic,plan,reply",
    [
        (
            "Compare Gmail and Notion, plan around my available time "
            "and draft a reply.",
            ("gmail", "notion"),
            "",
            "today",
            True,
        ),
        (
            "Cross-check my inbox against my notes about Aurora. What should I focus "
            "on today? Write back for my approval.",
            ("gmail", "notion"),
            "aurora",
            "today",
            True,
        ),
        (
            "Look through my notes on robotics and organize tomorrow's workload.",
            ("notion",),
            "robotics",
            "tomorrow",
            False,
        ),
        (
            "Check the invitation in my email and prepare a response I can review.",
            ("gmail",),
            "invitation",
            "none",
            True,
        ),
    ],
)
def test_workflow(monkeypatch, tmp_path, text, sources, topic, plan, reply):
    model = os.getenv("FRIDAY_TEST_MODEL", "groq/openai/gpt-oss-120b")
    groq = model.startswith("groq/")
    assert groq or model.startswith("nvidia/")
    assert os.getenv("GROQ_API_KEY" if groq else "NIM_API_KEY")
    monkeypatch.setenv("OPENJARVIS_HOME", str(tmp_path))
    host = "api.groq.com" if groq else "integrate.api.nvidia.com"
    sent = []
    send = httpx.Client._send_single_request

    def bounded(client, request):
        if (
            sent
            or request.url.host != host
            or not request.url.path.endswith("/chat/completions")
        ):
            pytest.fail("Unexpected request blocked")
        sent.append(True)
        return send(client, request)

    monkeypatch.setattr(httpx.Client, "_send_single_request", bounded)
    engine = CloudEngine() if groq else NIMEngine(host="https://" + host)
    try:
        agent = NativeOpenHandsAgent(
            engine, model, max_turns=1, temperature=0, max_tokens=800, tools=[]
        )
        with specialist_budget(agent._executor, None, agent._generate) as select:
            result = model_workflow(candidate(text), text, select, {})
        assert len(sent) == 1
        assert result and (
            result.sources,
            result.query.lower(),
            result.plan,
            result.reply,
        ) == (sources, topic, plan, reply)
    finally:
        engine.close()
