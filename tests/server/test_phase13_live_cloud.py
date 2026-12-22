"""Opt-in Phase XIII. One model request per case, no account access or tool calls."""

import json
import os

import httpx
import pytest

from openjarvis.agents import native_openhands
from openjarvis.connectors import chat_sources
from openjarvis.core.types import ToolResult
from openjarvis.engine.cloud import CloudEngine
from openjarvis.engine.nim import NIMEngine
from openjarvis.tools import description_loader
from openjarvis.tools.calculator import CalculatorTool
from openjarvis.tools.code_interpreter import CodeInterpreterTool
from openjarvis.tools.connected_search import ConnectedSearchTool, _summary
from openjarvis.tools.file_read import FileReadTool
from openjarvis.tools.item_tools import ItemStoreTool
from openjarvis.tools.think import ThinkTool
from openjarvis.tools.web_search import WebSearchTool

pytestmark = pytest.mark.skipif(
    os.getenv("FRIDAY_RUN_CLOUD_TESTS") != "1", reason="consumes provider quota"
)

COMPARE = "Does the poster deadline in my email match what I wrote in my notes?"


@pytest.mark.parametrize(
    "expected,question",
    [
        ("gmail", "What did the organizers say about the poster in my inbox?"),
        ("notion", "What did I jot down about the poster in my notes?"),
        ("both", COMPARE),
        ("summary", COMPARE),
    ],
)
def test_live_sources(expected, question, tmp_path, monkeypatch):
    model = os.getenv("FRIDAY_TEST_MODEL", "groq/openai/gpt-oss-120b")
    groq = model.startswith("groq/")
    assert groq or model.startswith("nvidia/")
    assert os.getenv("GROQ_API_KEY" if groq else "NIM_API_KEY")
    monkeypatch.setenv("OPENJARVIS_HOME", str(tmp_path))
    monkeypatch.setattr(native_openhands, "load_system_prompt_override", lambda _: None)
    monkeypatch.setattr(native_openhands, "load_few_shot_exemplars", lambda _: [])
    monkeypatch.setattr(description_loader, "_cache", {})
    monkeypatch.setattr(
        chat_sources, "state", lambda _: {"synced_at": "synthetic", "cloud": True}
    )
    host = "api.groq.com" if groq else "integrate.api.nvidia.com"
    sent = []
    send = httpx.Client._send_single_request

    def once(client, request):
        if (
            sent
            or request.url.host != host
            or not request.url.path.endswith("/chat/completions")
        ):
            pytest.fail("Unexpected request or retry blocked")
        sent.append(True)
        return send(client, request)

    monkeypatch.setattr(httpx.Client, "_send_single_request", once)
    engine = CloudEngine() if groq else NIMEngine(host="https://" + host)
    try:
        agent = native_openhands.NativeOpenHandsAgent(
            engine,
            model,
            max_turns=1,
            temperature=0,
            max_tokens=640,
            tools=[
                CodeInterpreterTool(),
                WebSearchTool(),
                FileReadTool(),
                CalculatorTool(),
                ThinkTool(),
                ItemStoreTool(str(tmp_path / "demo.db")),
                ConnectedSearchTool(),
            ],
        )
        calls = []

        def intercept(call, *, offered):
            assert agent._executor.catalog.accepts(call, offered)
            calls.append((call.name, json.loads(call.arguments)))
            return ToolResult(call.name, "Synthetic test ended before execution.")

        monkeypatch.setattr(agent._executor, "execute", intercept)
        if expected != "summary":
            agent.run(question)
            assert [name for name, _ in calls] == ["connected_search"]
            assert calls[0][1]["source"] == expected
            assert "poster" in calls[0][1]["query"].lower()
        else:
            hits = [
                {
                    "source": "gmail",
                    "excerpt": "Poster submission deadline June 12, 2027.",
                },
                {
                    "source": "notion",
                    "excerpt": "Poster submission deadline June 9, 2027.",
                },
            ]
            answer = _summary(agent, question, hits, {}).lower()
            assert (
                "12" in answer
                and "9" in answer
                and any(
                    term in answer
                    for term in ["differ", "conflict", "no", "mismatch", "disagree"]
                )
            ), answer
        assert len(sent) == 1
    finally:
        engine.close()
