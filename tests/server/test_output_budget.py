"""Client ceilings, automatic headroom and safe handling of truncated actions."""

from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient

from friday.agents.native_openhands import NativeOpenHandsAgent
from friday.core.config import JarvisConfig
from friday.core.types import Message, Role
from friday.server.app import create_app
from friday.tools.item_store import ItemStore
from friday.tools.item_tools import ItemStoreTool


@pytest.fixture
def chat(tmp_path):
    cfg = JarvisConfig()
    cfg.intelligence.max_tokens = 3000
    cfg.capture.enabled = cfg.reminders.enabled = cfg.agent.context_from_memory = False
    cfg.telemetry.db_path = str(tmp_path / "stats.db")
    engine = MagicMock(engine_id="mock")
    path = str(tmp_path / "items.db")
    agent = NativeOpenHandsAgent(engine, "mock", tools=[ItemStoreTool(path)])
    with TestClient(create_app(engine, "mock", agent=agent, config=cfg)) as client:
        yield client, engine, path


@pytest.mark.parametrize("stream", [False, True])
def test_auto_respects_configuration_and_explicit_limits(chat, stream):
    client, engine, _ = chat
    engine.generate.return_value = {"content": "Answer", "usage": {}}
    request = dict(
        model="mock", stream=stream, messages=[dict(role="user", content="Hello")]
    )
    for cap in (None, 256, 8192, None):
        body = request if cap is None else dict(request, max_tokens=cap)
        response = client.post("/v1/chat/completions", json=body)
        assert response.status_code == 200 and "Answer" in response.text
        assert engine.generate.call_args.kwargs["max_tokens"] == (cap or 3000)
    invalid = client.post("/v1/chat/completions", json=dict(request, max_tokens=0))
    assert invalid.status_code == 422
    assert engine.generate.call_count == 4


@pytest.mark.parametrize("stream", [False, True])
def test_length_limited_call_never_executes(chat, stream):
    client, engine, path = chat
    engine.generate.return_value = {
        "content": "Added",
        "finish_reason": "length",
        "tool_calls": [
            {
                "id": "add",
                "name": "item_store",
                "arguments": '{"action":"add","item_type":"task","title":"Test"}',
            }
        ],
    }
    response = client.post(
        "/v1/chat/completions",
        json={
            "model": "mock",
            "stream": stream,
            "max_tokens": 32,
            "messages": [{"role": "user", "content": "Save a task called Test"}],
        },
    )
    assert response.status_code == 200
    assert "output_limit" in response.text and "length" in response.text
    assert "output limit" in response.text and "Added" not in response.text
    assert engine.generate.call_count == 1
    with ItemStore(path) as store:
        assert store.list_items() == []


@pytest.mark.parametrize(
    "model,expected", [("mock", 1024), ("groq/openai/gpt-oss-120b", 2048)]
)
def test_interpreter_headroom_and_answer_budget_are_independent(model, expected):
    engine = MagicMock()
    engine.generate.return_value = {"content": "ok"}
    agent = NativeOpenHandsAgent(engine, model, max_tokens=8192)
    messages = [Message(role=Role.USER, content="Short structured query")]
    agent._generate(messages, response_format={"type": "json_object"})
    assert engine.generate.call_args.kwargs["max_tokens"] == expected
    agent._generate(messages)
    assert engine.generate.call_args.kwargs["max_tokens"] == 8192
    agent._max_tokens = 128
    agent._generate(messages, response_format={"type": "json_object"})
    assert engine.generate.call_args.kwargs["max_tokens"] == 128
