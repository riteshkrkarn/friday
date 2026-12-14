"""Agent provider retries remain bounded and do not repeat completed tools."""

import threading
from unittest.mock import MagicMock

import httpx
import pytest

from openjarvis.agents.native_openhands import NativeOpenHandsAgent
from openjarvis.core.types import Message, Role


def provider_error(status, retry_after=None):
    request = httpx.Request("POST", "https://provider.invalid")
    headers = {"retry-after": retry_after} if retry_after else {}
    response = httpx.Response(status, request=request, headers=headers)
    return httpx.HTTPStatusError("provider error", request=request, response=response)


@pytest.mark.parametrize("status", [429, 503])
def test_transient_error_retries_the_same_step_once(monkeypatch, status):
    agent = NativeOpenHandsAgent(MagicMock(), "test-model")
    agent._generate = MagicMock(side_effect=[provider_error(status), {"content": "ok"}])
    wait = MagicMock()
    monkeypatch.setattr("openjarvis.agents.native_openhands.time.sleep", wait)
    messages = [Message(role=Role.USER, content="Original objective"),
                Message(role=Role.TOOL, content="Completed result", tool_call_id="one")]
    assert agent._generate_with_transient_retry(messages)["content"] == "ok"
    assert agent._generate.call_count == 2
    assert agent._generate.call_args_list[0].args[0] is messages
    assert agent._generate.call_args_list[1].args[0] is messages
    wait.assert_called_once_with(0.25)


@pytest.mark.parametrize("error", [provider_error(400), provider_error(429, "30"),
                                    provider_error(503, "tomorrow")])
def test_nontransient_and_long_retry_windows_do_not_retry(monkeypatch, error):
    agent = NativeOpenHandsAgent(MagicMock(), "test-model")
    agent._generate = MagicMock(side_effect=error)
    wait = MagicMock()
    monkeypatch.setattr("openjarvis.agents.native_openhands.time.sleep", wait)
    with pytest.raises(httpx.HTTPStatusError):
        agent._generate_with_transient_retry([])
    assert agent._generate.call_count == 1
    wait.assert_not_called()


def test_cancelled_request_does_not_retry():
    agent = NativeOpenHandsAgent(MagicMock(), "test-model")
    agent._generate = MagicMock(side_effect=provider_error(503))
    agent._executor._cancel_event = threading.Event()
    agent._executor._cancel_event.set()
    with pytest.raises(httpx.HTTPStatusError):
        agent._generate_with_transient_retry([])
    assert agent._generate.call_count == 1


def test_second_failure_is_not_retried_again(monkeypatch):
    agent = NativeOpenHandsAgent(MagicMock(), "test-model")
    agent._generate = MagicMock(side_effect=provider_error(503))
    monkeypatch.setattr("openjarvis.agents.native_openhands.time.sleep", lambda delay: None)
    with pytest.raises(httpx.HTTPStatusError):
        agent._generate_with_transient_retry([])
    assert agent._generate.call_count == 2
