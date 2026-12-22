"""Opt-in, synthetic first choices only. No tools are executed."""

import json
import os

import httpx
import pytest

from openjarvis.agents import native_openhands
from openjarvis.core.types import ToolResult
from openjarvis.engine.cloud import CloudEngine
from openjarvis.engine.nim import NIMEngine
from openjarvis.tools import description_loader
from openjarvis.tools.calculator import CalculatorTool
from openjarvis.tools.code_interpreter import CodeInterpreterTool
from openjarvis.tools.file_read import FileReadTool
from openjarvis.tools.item_tools import ItemStoreTool
from openjarvis.tools.think import ThinkTool
from openjarvis.tools.web_search import WebSearchTool
from tests.server.test_phase12_catalog import ParcelLookup

pytestmark = pytest.mark.skipif(
    os.getenv("FRIDAY_RUN_CLOUD_TESTS") != "1", reason="consumes provider quota"
)


@pytest.mark.parametrize(
    "request_text,expected",
    [
        (
            "A group of 17 split a bill of 843.75 with a 13% tip. What does each owe?",
            "calculator",
        ),
        (
            "Check the latest public results. "
            "Who won best picture at the most recent Oscars?",
            "web_search",
        ),
        ("Pull out the main points from the local file demo/outline.txt.", "file_read"),
        ("Which of my saved projects are still underway?", "item_store"),
        ("Where has parcel P-462 got to?", "dispatch_board"),
        ("Make this warmer in one sentence. 'Thanks for coming.'", None),
    ],
    ids=["arithmetic", "public", "file", "today", "extension", "no-tool"],
)
def test_live_choice(tmp_path, monkeypatch, request_text, expected):
    model = os.getenv("FRIDAY_TEST_MODEL", "groq/openai/gpt-oss-120b")
    groq = model.startswith("groq/")
    assert groq or model.startswith("nvidia/")
    assert os.getenv("GROQ_API_KEY" if groq else "NIM_API_KEY")
    monkeypatch.setenv("OPENJARVIS_HOME", str(tmp_path))
    monkeypatch.setattr(native_openhands, "load_system_prompt_override", lambda _: None)
    monkeypatch.setattr(native_openhands, "load_few_shot_exemplars", lambda _: [])
    monkeypatch.setattr(description_loader, "_cache", {})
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
                ParcelLookup(),
            ],
        )
        calls = []

        def intercept(call, *, offered):
            assert agent._executor.catalog.accepts(call, offered)
            calls.append((call.name, json.loads(call.arguments)))
            return ToolResult(call.name, "Synthetic test ended before execution.")

        monkeypatch.setattr(agent._executor, "execute", intercept)
        result = agent.run(request_text)
        assert len(sent) == 1
        assert [name for name, _ in calls] == ([expected] if expected else [])
        if not expected:
            assert result.content.strip()
        elif expected == "dispatch_board":
            assert calls[0][1]["tracking"] == "P-462"
        elif expected == "file_read":
            assert calls[0][1]["path"] == "demo/outline.txt"
        elif expected == "item_store":
            assert calls[0][1]["action"] == "list"
            assert calls[0][1]["item_type"] == "project"
            assert calls[0][1]["status"] == "in_progress"
    finally:
        engine.close()
