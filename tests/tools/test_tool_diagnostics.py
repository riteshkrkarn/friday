"""Executor diagnostics should expose timing without leaking tool data."""

import json
import logging
import threading

import pytest

from openjarvis.core.types import ToolCall, ToolResult
from openjarvis.tools._stubs import BaseTool, ToolExecutor, ToolSpec


class DiagnosticTool(BaseTool):
    def __init__(self, mode, release):
        self.mode = mode
        self.release = release

    @property
    def spec(self):
        return ToolSpec(name="diagnostic", description="test", timeout_seconds=0.05)

    def execute(self, **params):
        if self.mode == "timeout":
            self.release.wait(2)
        if self.mode == "exception":
            raise RuntimeError("secret exception text")
        return ToolResult(tool_name="diagnostic", content="secret result text", success=self.mode == "success")


@pytest.mark.parametrize("mode", ["success", "failure", "exception", "timeout"])
def test_tool_step_diagnostics_are_bounded_and_redacted(caplog, mode):
    release = threading.Event()
    executor = ToolExecutor([DiagnosticTool(mode, release)])
    try:
        with caplog.at_level(logging.INFO, logger="openjarvis.tools._stubs"):
            executor.execute(ToolCall(id="call", name="diagnostic", arguments=json.dumps({"token": "secret argument"})))
    finally:
        release.set()
    messages = [record.message for record in caplog.records if record.message.startswith("Tool step ")]
    assert len(messages) == 1
    assert f"outcome={mode}" in messages[0]
    assert "elapsed_seconds=" in messages[0]
    assert "secret" not in messages[0]
