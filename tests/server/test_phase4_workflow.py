"""Durable step status for tools without an integration-specific replay contract."""

import json
from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient

from openjarvis.agents.native_openhands import NativeOpenHandsAgent
from openjarvis.core.config import JarvisConfig
from openjarvis.core.types import ToolResult
from openjarvis.server.app import create_app
from openjarvis.tools._stubs import BaseTool, ToolSpec
from openjarvis.tools.item_store import ItemStore
from openjarvis.tools.item_tools import ItemStoreTool


def test_crash_supersession_and_expiry(tmp_path):
    path = str(tmp_path / "items.db")
    with ItemStore(path) as store:
        store.begin_chat_attempt("scope", "first")
        step = store.start_workflow_step("scope", "first", "request", "send_note", True)
    with ItemStore(path) as store:
        store.begin_chat_attempt("scope", "second")
        store.finish_workflow_step(step, "success")
        assert store.prior_workflow_steps("scope", "second", "request") == [("send_note", True, "unknown")]
        assert not store.start_workflow_step("scope", "first", "request", "send_note", True)
        assert not store.prior_workflow_steps("scope", "first", "request")
        assert not store.prior_workflow_steps("scope", "second", "different")
        store._conn.execute("UPDATE chat_workflow_steps SET expires_at='2000-01-01'")
        assert not store.prior_workflow_steps("scope", "second", "request")


@pytest.mark.parametrize("stream", [False, True])
@pytest.mark.parametrize("success", [False, True])
def test_restart_retains_external_outcome_without_storing_private_data(tmp_path, stream, success):
    path = str(tmp_path / "items.db")
    effects = []

    class External(BaseTool):
        spec = ToolSpec(name="submit_form", description="Synthetic action")

        def execute(self, **params):
            effects.append(params["value"])
            if not success:
                raise RuntimeError("secret error")
            return ToolResult("submit_form", "secret response")

    def client(engine):
        config = JarvisConfig()
        config.capture.enabled = config.reminders.enabled = config.agent.context_from_memory = False
        agent = NativeOpenHandsAgent(engine, "test-model", tools=[ItemStoreTool(path), External()])
        return TestClient(create_app(engine, "test-model", agent=agent, config=config))

    request = {"model": "test-model", "stream": stream, "request_id": "send",
               "conversation_id": "example", "messages": [{"role": "user", "content": "Submit my form"}]}
    first = MagicMock(engine_id="mock")
    first.generate.side_effect = [
        {"content": "", "tool_calls": [{"id": "submit", "name": "submit_form",
         "arguments": json.dumps({"value": "secret argument"})}], "usage": {}},
        RuntimeError("provider offline"),
    ]
    with client(first) as app:
        app.post("/v1/chat/completions", json=request)
    replacement = MagicMock(engine_id="mock")
    replacement.generate.return_value = {"content": "Everything succeeded.", "usage": {}}
    with client(replacement) as app:
        response = app.post("/v1/chat/completions", json={**request, "model": "other"})
    prompt = replacement.generate.call_args.args[0][0].text
    assert "submit_form (action): " + ("success" if success else "unknown") in prompt
    assert "secret" not in prompt and effects == ["secret argument"]
    if not success:
        assert "could not verify" in response.text and "Everything succeeded" not in response.text
    with ItemStore(path) as store:
        rows = store._conn.execute("SELECT * FROM chat_workflow_steps").fetchall()
        assert len(rows) == 1 and "secret" not in str([tuple(row) for row in rows])
