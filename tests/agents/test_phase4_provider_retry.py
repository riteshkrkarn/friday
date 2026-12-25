"""Agent provider retries remain bounded and do not repeat completed tools."""

import threading
from unittest.mock import MagicMock

import httpx
import pytest

from friday.agents.native_openhands import NativeOpenHandsAgent
from friday.core.types import Message, Role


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
    monkeypatch.setattr("friday.agents.native_openhands.time.sleep", wait)
    messages = [
        Message(role=Role.USER, content="Original objective"),
        Message(role=Role.TOOL, content="Completed result", tool_call_id="one"),
    ]
    assert agent._generate_with_transient_retry(messages)["content"] == "ok"
    assert agent._generate.call_count == 2
    assert agent._generate.call_args_list[0].args[0] is messages
    assert agent._generate.call_args_list[1].args[0] is messages
    wait.assert_called_once_with(0.25)


@pytest.mark.parametrize(
    "error",
    [provider_error(400), provider_error(429, "30"), provider_error(503, "tomorrow")],
)
def test_nontransient_and_long_retry_windows_do_not_retry(monkeypatch, error):
    agent = NativeOpenHandsAgent(MagicMock(), "test-model")
    agent._generate = MagicMock(side_effect=error)
    wait = MagicMock()
    monkeypatch.setattr("friday.agents.native_openhands.time.sleep", wait)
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
    monkeypatch.setattr("friday.agents.native_openhands.time.sleep", lambda delay: None)
    with pytest.raises(httpx.HTTPStatusError):
        agent._generate_with_transient_retry([])
    assert agent._generate.call_count == 2


@pytest.mark.parametrize("status", [429, 503])
def test_six_routes_share_one_recovery_per_message(monkeypatch, status):
    from friday.engine.multi import MultiEngine

    engines = []
    routes = []
    for i in range(6):
        key = f"provider-{i}"
        engine = MagicMock()
        engine.list_models.return_value = [key]
        engine.generate.side_effect = provider_error(status, "1")
        engines.append((key, engine))
        routes.append((key, key))
    router = MultiEngine(engines, fallbacks=routes)
    now = 0
    router._health.clock = lambda: now
    agent = NativeOpenHandsAgent(router, "provider-0")
    wait = MagicMock()
    monkeypatch.setattr("friday.agents.native_openhands.time.sleep", wait)
    # The primary stays pinned. The failed fallback cools down for one
    # second, so the next message uses a different backup until it recovers.
    for now, expected in (
        (0, [1, 1, 0, 0, 0, 0]),
        (0.5, [2, 1, 1, 0, 0, 0]),
        (1, [3, 2, 1, 0, 0, 0]),
    ):
        with pytest.raises(httpx.HTTPStatusError):
            agent.run("Explain the sky")
        assert [engine.generate.call_count for _, engine in engines] == expected
    wait.assert_not_called()


def test_successful_fallback_is_kept_for_remaining_steps():
    from friday.engine.multi import MultiEngine
    from friday.engine.recovery import recovery_scope

    primary = MagicMock()
    primary.list_models.return_value = ["first"]
    primary.generate.side_effect = provider_error(429, "30")
    other = MagicMock()
    other.list_models.return_value = ["second"]
    other.generate.side_effect = [{"content": "work"}, provider_error(503)]
    router = MultiEngine(
        [("p", primary), ("s", other)], fallbacks=[("first", "p"), ("second", "s")]
    )
    agent = NativeOpenHandsAgent(router, "first")
    with recovery_scope():
        assert agent._generate_with_transient_retry([])["content"] == "work"
        with pytest.raises(httpx.HTTPStatusError):
            agent._generate_with_transient_retry([])
    assert primary.generate.call_count == 1
    assert other.generate.call_count == 2


def test_deadline_hint_and_quota_message(monkeypatch):
    from friday.engine.recovery import retry_after
    from friday.server.routes import _agent_error_message

    monkeypatch.setattr("friday.engine.recovery.time.time", lambda: 0)
    error = provider_error(429, "Thu, 01 Jan 1970 00:00:42 GMT")
    assert retry_after(error) == 42
    assert "42 seconds" in _agent_error_message(error)
    assert "provider error" not in _agent_error_message(error)
