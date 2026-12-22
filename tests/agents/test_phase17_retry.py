"""Exercise the process-wide hybrid SDK wrapper underneath the Chat retry policy."""

from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from openjarvis.agents.hybrid import _openai_retry as retry
from openjarvis.agents.native_openhands import NativeOpenHandsAgent
from tests.agents.test_phase4_provider_retry import provider_error


@pytest.mark.parametrize("wait, attempts", [("13", 1), ("1", 2)])
def test_interactive_agent_owns_cloud_retries(monkeypatch, wait, attempts):
    monkeypatch.setattr(retry, "_is_retryable", lambda exc: True)
    sleep = MagicMock()
    monkeypatch.setattr(retry.time, "sleep", sleep)
    error = provider_error(429, wait)
    create = MagicMock(side_effect=[error, {"content": "ok"}])
    resource = SimpleNamespace(_client=SimpleNamespace(max_retries=0))
    wrapped = retry._wrap_create(create)
    agent = NativeOpenHandsAgent(MagicMock(), "test-model")
    agent._generate = lambda messages: wrapped(resource, messages=messages)
    if attempts == 1:
        with pytest.raises(type(error)):
            agent._generate_with_transient_retry([])
        sleep.assert_not_called()
    else:
        assert agent._generate_with_transient_retry([])["content"] == "ok"
        sleep.assert_called_once_with(1)
    assert create.call_count == attempts


def test_hybrid_batch_client_keeps_backoff(monkeypatch):
    monkeypatch.setattr(retry, "_is_retryable", lambda exc: True)
    monkeypatch.setattr(retry, "_MAX_RETRIES", 1)
    sleep = MagicMock()
    monkeypatch.setattr(retry.time, "sleep", sleep)
    create = MagicMock(side_effect=[provider_error(429, "13"), "ok"])
    resource = SimpleNamespace(_client=SimpleNamespace(max_retries=4))
    assert retry._wrap_create(create)(resource) == "ok"
    assert create.call_count == 2
    sleep.assert_called_once()
