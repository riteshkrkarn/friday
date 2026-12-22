"""Optional catalog choice test. Four synthetic prompts, no integrated tool calls."""

import json
import os

import httpx
import pytest

from openjarvis.agents.native_openhands import (
    OPENHANDS_SYSTEM_PROMPT,
    NativeOpenHandsAgent,
)
from openjarvis.core.types import Message, Role
from openjarvis.engine.cloud import CloudEngine
from openjarvis.engine.nim import NIMEngine
from openjarvis.skills.approved_sources import GITHUB, LEARN, SELLBIRD, YOUTUBE
from openjarvis.skills.integrations import APPS, IntegrationTool
from openjarvis.tools import description_loader
from openjarvis.tools.calculator import CalculatorTool
from openjarvis.tools.catalog import describe
from openjarvis.tools.think import ThinkTool
from openjarvis.tools.web_search import WebSearchTool

pytestmark = pytest.mark.skipif(
    os.getenv("FRIDAY_RUN_CLOUD_TESTS") != "1", reason="consumes provider quota"
)


@pytest.mark.parametrize(
    "expected,question",
    [
        (SELLBIRD, "Which outreach drafts or leads are waiting on me to review?"),
        (LEARN, "Based on my last practice sessions, what should I study next?"),
        (
            GITHUB,
            "What fix do the maintainers suggest in https://github.com/example/studio/issues/12?",
        ),
        (
            YOUTUBE,
            "Summarize the captions for https://www.youtube.com/watch?v=abcdefghijk",
        ),
    ],
)
def test_live_choices(expected, question, tmp_path, monkeypatch):
    model = os.getenv("FRIDAY_TEST_MODEL", "groq/openai/gpt-oss-120b")
    groq = model.startswith("groq/")
    assert groq or model.startswith("nvidia/")
    assert os.getenv("GROQ_API_KEY" if groq else "NIM_API_KEY")
    monkeypatch.setenv("OPENJARVIS_HOME", str(tmp_path))
    monkeypatch.setattr(description_loader, "_cache", {})
    host = "api.groq.com" if groq else "integrate.api.nvidia.com"
    sent = []
    send = httpx.Client._send_single_request

    def bounded(client, request):
        if (
            sent
            or request.url.host != host
            or not request.url.path.endswith("/chat/completions")
        ):
            pytest.fail("Unexpected provider request blocked")
        sent.append(True)
        return send(client, request)

    monkeypatch.setattr(httpx.Client, "_send_single_request", bounded)
    engine = CloudEngine() if groq else NIMEngine(host="https://" + host)
    try:
        agent = NativeOpenHandsAgent(
            engine,
            model,
            max_turns=1,
            temperature=0,
            max_tokens=650,
            tools=[CalculatorTool(), ThinkTool(), WebSearchTool()],
        )
        # Exercise the model's choice independently of deterministic URL routing.
        # Use the real schemas without connecting to any app or executing a tool.
        for key in APPS:
            tool = IntegrationTool(key, agent._executor)
            tool.verified = True
            agent._tools.append(tool)
            agent._executor._tools[key] = tool
        entries = agent._executor.catalog.for_request(question)
        prompt = OPENHANDS_SYSTEM_PROMPT.format(tool_descriptions=describe(entries))
        answer = agent._generate(
            [
                Message(role=Role.SYSTEM, content=prompt),
                Message(role=Role.USER, content=question),
            ],
            tools=[entry.function() for entry in entries],
        )
        calls = answer.get("tool_calls") or []
        if calls:
            proposed = [(call["name"], call["arguments"]) for call in calls]
        else:
            content, _ = agent._prepare_text_response(answer.get("content") or "")
            proposed = [agent._extract_tool_call(content)]
        assert len(sent) == 1
        assert len(proposed) == 1 and proposed[0] and proposed[0][0] == expected, (
            model,
            proposed,
        )
        args = proposed[0][1]
        assert (json.loads(args) if isinstance(args, str) else args) == {}, model
    finally:
        engine.close()
