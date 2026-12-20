"""Cancellation releases the agent without pretending a running tool stopped."""

import json
import threading
from concurrent.futures import Future, ThreadPoolExecutor
from unittest.mock import MagicMock

import pytest

from openjarvis.agents.native_openhands import NativeOpenHandsAgent
from openjarvis.core.types import ToolCall, ToolResult
from openjarvis.tools._stubs import BaseTool, ToolExecutor, ToolSpec


class BlockingTool(BaseTool):
    tool_id = "blocking_test"

    def __init__(self, started, release):
        self.started = started
        self.release = release

    @property
    def spec(self):
        return ToolSpec(name=self.tool_id, description="Synthetic blocking tool", timeout_seconds=30)

    def execute(self, **kwargs):
        self.started.set()
        self.release.wait(timeout=5)
        return ToolResult(tool_name=self.tool_id, content="Finished")


def test_cancelled_running_tool_returns_promptly_with_unknown_outcome():
    started, release, cancelled = threading.Event(), threading.Event(), threading.Event()
    executor = ToolExecutor([BlockingTool(started, release)])
    executor._cancel_event = cancelled
    try:
        with ThreadPoolExecutor(max_workers=1) as pool:
            run = pool.submit(executor.execute, ToolCall("one", "blocking_test", "{}"))
            assert started.wait(timeout=3)
            cancelled.set()
            result = run.result(timeout=2)
        assert not result.success and result.metadata["cancelled"]
        assert result.metadata["outcome_unknown"]
    finally:
        release.set()


def test_agent_does_not_call_model_again_after_tool_cancellation():
    started, release, cancelled = threading.Event(), threading.Event(), threading.Event()
    engine = MagicMock()
    engine.engine_id = "mock"
    engine.generate.return_value = {"content": "", "usage": {}, "tool_calls": [{
        "id": "one", "name": "blocking_test", "arguments": json.dumps({}),
    }]}
    agent = NativeOpenHandsAgent(engine, "test-model", tools=[BlockingTool(started, release)])
    agent._executor._cancel_event = cancelled
    try:
        with ThreadPoolExecutor(max_workers=1) as pool:
            run = pool.submit(agent.run, "Run the synthetic tool")
            assert started.wait(timeout=3)
            cancelled.set()
            with pytest.raises(RuntimeError, match="stopped"):
                run.result(timeout=2)
        engine.generate.assert_called_once()
    finally:
        release.set()


def test_queued_tool_cancelled_before_start_has_known_outcome(monkeypatch):
    from openjarvis.tools import _stubs

    cancelled = threading.Event()
    future = Future()

    def submit(*args, **kwargs):
        cancelled.set()
        return future

    monkeypatch.setattr(_stubs._TOOL_RUNNER, "submit", submit)
    executor = ToolExecutor([BlockingTool(threading.Event(), threading.Event())])
    executor._cancel_event = cancelled
    result = executor.execute(ToolCall("one", "blocking_test", "{}"))
    assert not result.success and result.metadata["cancelled"]
    assert not result.metadata["outcome_unknown"] and future.cancelled()
