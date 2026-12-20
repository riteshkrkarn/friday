"""The assistant sees the running capabilities, not every registered tool."""

from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient

from openjarvis.agents.native_openhands import NativeOpenHandsAgent
from openjarvis.core.config import JarvisConfig
from openjarvis.prompt.builder import SystemPromptBuilder
from openjarvis.server.app import create_app
from openjarvis.tools.item_tools import ItemStoreTool


@pytest.mark.parametrize("stream", [False, True])
def test_chat_receives_live_capabilities_and_identity(stream):
    config = JarvisConfig()
    config.agent.context_from_memory = False
    engine = MagicMock()
    engine.engine_id = "mock"
    engine.generate.return_value = {"content": "I can manage items.", "usage": {}}
    agent = NativeOpenHandsAgent(
        engine,
        "test-model",
        tools=[ItemStoreTool()],
        prompt_builder=SystemPromptBuilder(
            agent_template=config.agent.default_system_prompt,
            memory_files_config=config.memory_files,
            system_prompt_config=config.system_prompt,
        ),
    )
    app = create_app(engine, "test-model", agent=agent, config=config)
    with TestClient(app) as client:
        status = client.get("/v1/capabilities").json()
        response = client.post(
            "/v1/chat/completions",
            json={
                "model": "test-model",
                "messages": [{"role": "user", "content": "How can you help with my internship?"}],
                "stream": stream,
            },
        )
    assert response.status_code == 200
    assert [tool["name"] for tool in status["chat_tools"]] == ["item_store"]
    assert status["features"]["morning_brief"] is True
    assert status["features"]["memory_recall_enabled"] is False
    prompt = engine.generate.call_args.args[0][0].text
    assert "You are Friday" in prompt
    assert "item_store" in prompt
    assert "Morning brief in Today: available" in prompt
    assert "Memory recall in chat: not currently available" in prompt


def test_direct_chat_has_no_server_tools_and_keeps_identity():
    config = JarvisConfig()
    config.agent.context_from_memory = False
    engine = MagicMock()
    engine.generate.return_value = {"content": "Hello", "usage": {}}
    app = create_app(engine, "test-model", config=config)
    with TestClient(app) as client:
        assert client.get("/v1/capabilities").json()["chat_tools"] == []
        response = client.post(
            "/v1/chat/completions",
            json={"model": "test-model", "messages": [{"role": "user", "content": "Hello"}]},
        )
    assert response.status_code == 200
    prompt = engine.generate.call_args.args[0][0].text
    assert "You are Friday" in prompt
    assert "Tools exposed to this chat" in prompt
    assert "- None" in prompt


def test_caller_system_prompt_is_preserved():
    config = JarvisConfig()
    config.agent.context_from_memory = False
    engine = MagicMock()
    engine.generate.return_value = {"content": "Hello", "usage": {}}
    app = create_app(engine, "test-model", config=config)
    with TestClient(app) as client:
        response = client.post(
            "/v1/chat/completions",
            json={
                "model": "test-model",
                "messages": [
                    {"role": "system", "content": "Custom instructions"},
                    {"role": "user", "content": "Hello"},
                ],
            },
        )
    assert response.status_code == 200
    prompt = engine.generate.call_args.args[0][0].text
    assert prompt == "Custom instructions"


def test_capability_status_tracks_service_lifecycle(tmp_path):
    from openjarvis.reminders.scheduler import DailyReminderScheduler
    from openjarvis.server.capabilities import capability_snapshot

    engine = MagicMock()
    app = create_app(engine, "test-model", config=JarvisConfig())
    scheduler = DailyReminderScheduler(db_path=str(tmp_path / "items.db"))
    memory = MagicMock()
    memory.is_running = False
    app.state.friday_reminder_scheduler = scheduler
    app.state.memory_service = memory

    before = capability_snapshot(app)["features"]
    assert before["daily_reminders_running"] is False
    assert before["automatic_memory_enabled"] is False
    scheduler.start()
    try:
        memory.is_running = True
        running = capability_snapshot(app)["features"]
        assert running["daily_reminders_running"] is True
        assert running["automatic_memory_enabled"] is True
    finally:
        scheduler.stop()
    assert capability_snapshot(app)["features"]["daily_reminders_running"] is False
