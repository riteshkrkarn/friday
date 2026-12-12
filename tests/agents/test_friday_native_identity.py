"""Friday's identity must accompany the native agent's tool instructions."""

from unittest.mock import MagicMock, patch

import pytest

from openjarvis.agents._stubs import AgentContext
from openjarvis.agents.native_openhands import NativeOpenHandsAgent
from openjarvis.core.config import JarvisConfig
from openjarvis.core.types import Message, Role
from openjarvis.prompt.builder import SystemPromptBuilder


@pytest.mark.parametrize("contains_url", [False, True])
def test_native_agent_receives_identity_persona_and_history(tmp_path, contains_url):
    config = JarvisConfig()
    profile = tmp_path / "USER.md"
    profile.write_text("PROFILE_SENTINEL", encoding="utf-8")
    config.memory_files.user_path = str(profile)
    builder = SystemPromptBuilder(
        agent_template=config.agent.default_system_prompt,
        memory_files_config=config.memory_files,
        system_prompt_config=config.system_prompt,
    )
    engine = MagicMock()
    engine.generate.return_value = {"content": "Hello", "usage": {}}
    agent = NativeOpenHandsAgent(engine, "test-model", prompt_builder=builder)
    context = AgentContext()
    context.conversation.add(Message(role=Role.USER, content="Previous conversation"))

    with patch.object(agent, "_expand_urls", return_value=("Current request", contains_url)):
        agent.run("Current request", context=context)

    messages = engine.generate.call_args.args[0]
    assert messages[0].role == Role.SYSTEM
    assert "You are Friday" in messages[0].text
    assert "PROFILE_SENTINEL" in messages[0].text
    assert "current local time" in messages[0].text
    assert any(m.text == "Previous conversation" for m in messages)
    if not contains_url:
        assert "Action Input:" in messages[0].text


def test_native_agent_does_not_promise_unavailable_tools():
    engine = MagicMock()
    engine.generate.return_value = {"content": "Hello", "usage": {}}
    agent = NativeOpenHandsAgent(engine, "test-model", tools=[])
    agent.run("What can you do?")
    prompt = engine.generate.call_args.args[0][0].text
    assert "only the tools listed above" in prompt
    assert "Do NOT say you cannot browse" not in prompt
    assert "only when code_interpreter is available" in prompt
