"""Groq discovery and tool-calling through the cloud engine."""

from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from openjarvis.core.types import Message, Role
from openjarvis.engine.cloud import CloudEngine


@pytest.fixture
def groq_engine(monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "test-key")
    client = MagicMock()
    monkeypatch.setattr("openai.OpenAI", lambda **kwargs: client)
    engine = CloudEngine()
    yield engine, client
    engine.close()


def test_groq_alone_is_discoverable_and_closed(groq_engine):
    engine, client = groq_engine
    assert engine.health()
    assert engine.can_serve("groq/openai/gpt-oss-120b")
    assert "groq/openai/gpt-oss-120b" in engine.list_models()
    engine.close()
    client.close.assert_called_once()
    assert not engine.health()


def test_groq_client_has_bounded_request_timeout_and_no_hidden_sdk_retries(monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "test-key")
    calls = []

    def client_factory(**kwargs):
        calls.append(kwargs)
        return MagicMock()

    monkeypatch.setattr("openai.OpenAI", client_factory)
    engine = CloudEngine()
    try:
        groq = next(call for call in calls if call.get("base_url") == "https://api.groq.com/openai/v1")
        assert 0 < groq["timeout"] < 300
        assert groq["max_retries"] == 0
    finally:
        engine.close()


def test_other_sdk_clients_have_bounded_timeouts_and_no_hidden_retries(monkeypatch):
    from tests.engine.conftest import CLOUD_KEY_ENV_VARS

    for key in CLOUD_KEY_ENV_VARS:
        monkeypatch.delenv(key, raising=False)
    for key in ("OPENAI_API_KEY", "ANTHROPIC_API_KEY", "OPENROUTER_API_KEY",
                "ATLASCLOUD_API_KEY", "MINIMAX_API_KEY", "DEEPSEEK_API_KEY"):
        monkeypatch.setenv(key, "test-key")
    calls = []

    def factory(**kwargs):
        calls.append(kwargs)
        return MagicMock()

    monkeypatch.setattr("openai.OpenAI", factory)
    monkeypatch.setattr("anthropic.Anthropic", factory)
    engine = CloudEngine()
    try:
        assert len(calls) == 6
        assert all(0 < call["timeout"] < 300 and call["max_retries"] == 0 for call in calls)
    finally:
        engine.close()


def test_groq_generate_preserves_tool_calls(groq_engine):
    engine, client = groq_engine
    function = SimpleNamespace(name="item_store", arguments='{"action":"list"}')
    tool = SimpleNamespace(id="call-1", function=function)
    message = SimpleNamespace(content=None, reasoning_content="", tool_calls=[tool])
    choice = SimpleNamespace(message=message, finish_reason="tool_calls")
    client.chat.completions.create.return_value = SimpleNamespace(
        choices=[choice], usage=None, model="openai/gpt-oss-120b"
    )
    result = engine.generate(
        [Message(role=Role.USER, content="List my tasks")],
        model="groq/openai/gpt-oss-120b",
        tools=[{"type": "function", "function": {"name": "item_store"}}],
    )
    assert result["tool_calls"] == [
        {"id": "call-1", "name": "item_store", "arguments": '{"action":"list"}'}
    ]
    assert (
        client.chat.completions.create.call_args.kwargs["model"]
        == "openai/gpt-oss-120b"
    )


@pytest.mark.asyncio
async def test_groq_stream_full_uses_groq_client_and_preserves_tools(groq_engine):
    engine, client = groq_engine
    function = SimpleNamespace(name="item_store", arguments="{}")
    tool = SimpleNamespace(index=0, id="call-1", function=function)
    delta = SimpleNamespace(content=None, tool_calls=[tool])
    choice = SimpleNamespace(delta=delta, finish_reason="tool_calls")
    client.chat.completions.create.return_value = [SimpleNamespace(choices=[choice])]
    chunks = [
        chunk
        async for chunk in engine.stream_full(
            [Message(role=Role.USER, content="List tasks")],
            model="groq/openai/gpt-oss-120b",
        )
    ]
    assert chunks[0].tool_calls[0]["function"]["name"] == "item_store"
    assert (
        client.chat.completions.create.call_args.kwargs["model"]
        == "openai/gpt-oss-120b"
    )
