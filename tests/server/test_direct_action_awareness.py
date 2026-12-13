"""Tool-less Friday chat must not imply that it changed personal data."""

from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient

from openjarvis.core.config import JarvisConfig
from openjarvis.server.app import create_app


def _client():
    engine = MagicMock()
    engine.engine_id = "mock"
    engine.generate.return_value = {"content": "A normal answer.", "usage": {}}

    async def stream(*args, **kwargs):
        yield "A normal answer."

    engine.stream = MagicMock(side_effect=stream)
    config = JarvisConfig()
    config.capture.enabled = False
    config.reminders.enabled = False
    config.analytics.enabled = False
    config.traces.enabled = False
    app = create_app(engine, "test-model", config=config)
    return TestClient(app), engine


@pytest.mark.parametrize("stream", [False, True])
@pytest.mark.parametrize("user_text,expected", [
    ("Save my task", "No item was saved or changed"),
    ("Friday, please delete my project", "No item was saved or changed"),
    ("Can you mark this task done?", "No item was saved or changed"),
    ("Remind me tomorrow", "No reminder was scheduled"),
])
def test_toolless_chat_refuses_clear_action_requests(stream, user_text, expected):
    client, engine = _client()
    with client:
        response = client.post("/v1/chat/completions", json={
            "model": "test-model", "stream": stream,
            "messages": [{"role": "user", "content": user_text}],
        })
    assert response.status_code == 200
    assert expected in response.text
    if stream:
        assert '"finish_reason":"stop"' in response.text
        assert "data: [DONE]" in response.text
    engine.generate.assert_not_called()
    engine.stream.assert_not_called()


@pytest.mark.parametrize("user_text", ["How do I save my task?", "Create a project plan"])
def test_toolless_chat_still_answers_information_requests(user_text):
    client, engine = _client()
    with client:
        response = client.post("/v1/chat/completions", json={
            "model": "test-model", "messages": [{"role": "user", "content": user_text}],
        })
    assert response.json()["choices"][0]["message"]["content"] == "A normal answer."
    engine.generate.assert_called_once()


def test_explicit_system_prompt_keeps_direct_api_behavior():
    client, engine = _client()
    with client:
        response = client.post("/v1/chat/completions", json={
            "model": "test-model", "messages": [
                {"role": "system", "content": "You are a simulator."},
                {"role": "user", "content": "Save my task"},
            ],
        })
    assert response.json()["choices"][0]["message"]["content"] == "A normal answer."
    engine.generate.assert_called_once()
