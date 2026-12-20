"""Run the real Friday server, agent and SQLite stores with a simulated engine."""

import json
from datetime import date
from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient

from openjarvis.agents.context_sources import needs_memory
from openjarvis.agents.native_openhands import NativeOpenHandsAgent
from openjarvis.core.config import JarvisConfig
from openjarvis.server.app import create_app
from openjarvis.tools.item_store import ItemStore
from tests.server.test_phase6_reports import ask
from tests.server.test_phase6_stores import friday


@pytest.mark.parametrize("stream", [False, True])
def test_native_review_scoped_to_today_preserves_records_and_reports_steps(
    tmp_path, stream
):
    path = tmp_path / "items.db"
    app, engine = friday(path)
    with ItemStore(str(path)) as db:
        db.add_item(
            "Lab prep", "task", due_date=date.today().isoformat(), notes="PRIVATE"
        )
        db.add_item("Demo", "project", status="done")
    with TestClient(app) as c:
        before = c.get("/v1/items").json()
        r = ask(c, "Prepare my weekly review", stream)
        assert all(t in r.text for t in ("Lab prep", "Demo", "Suggested plan"))
        assert "PRIVATE" not in r.text
        assert before == c.get("/v1/items").json()
        if stream:
            events = [
                json.loads(f.split("data: ")[1])
                for f in r.text.split("\n\n")
                if f.startswith("event: specialist_progress")
            ]
            assert [e["status"] for e in events] == ["running", "complete"] * 3
            assert "Lab prep" not in str(events)
        else:
            assert [s["role"] for s in r.json()["specialists"]] == [
                "workload",
                "portfolio",
                "planner",
            ]
            assert r.json()["interruption_reason"] is None
    engine.generate.assert_not_called()


def test_follow_up_and_ambiguous_delegation_never_write_or_infer(tmp_path):
    app, engine = friday(tmp_path / "items.db")
    with TestClient(app) as c:
        history = [
            {"role": "user", "content": "Plan my day"},
            {"role": "assistant", "content": "private history"},
        ]
        r = ask(c, "Make that a 2-session plan", history=history)
        assert "up to 2 sessions" in r.text and "private" not in r.text
        r = ask(c, "Delegate: delete my tasks", request_id="two").json()
        assert not r["specialists"] and not r["tool_outcomes"]
        assert "No work was delegated" in r["choices"][0]["message"]["content"]
        assert not needs_memory("Plan my week")
    engine.generate.assert_not_called()


def test_partial_when_tool_missing(tmp_path):
    config = JarvisConfig()
    config.capture.enabled = config.reminders.enabled = False
    config.agent.context_from_memory = False
    engine = MagicMock(engine_id="mock")
    agent = NativeOpenHandsAgent(engine, "mock", tools=[])
    with TestClient(create_app(engine, "mock", agent=agent, config=config)) as c:
        data = ask(c, "Plan my week").json()
        assert data["interruption_reason"] == "partial_delegation"
        assert [s["status"] for s in data["specialists"]] == ["failed", "skipped"]
        assert "withheld" in data["choices"][0]["message"]["content"]
    engine.generate.assert_not_called()


def test_caller_prompt_keeps_control(tmp_path):
    app, engine = friday(tmp_path / "items.db")
    engine.generate.return_value = {"content": "Caller answer", "usage": {}}
    with TestClient(app) as c:
        r = ask(
            c, "Plan my week", history=[{"role": "system", "content": "Write a haiku."}]
        )
        assert "Caller answer" in r.text and not r.json()["specialists"]
    engine.generate.assert_called_once()


@pytest.mark.parametrize("stream", [False, True])
def test_tool_throttle_keeps_completed_work_and_gives_safe_retry_delay(
    tmp_path, stream
):
    path = tmp_path / "items.db"
    app, engine = friday(path)
    with ItemStore(str(path)) as db:
        db.add_item("Lab prep", "task")
    limiter = MagicMock()
    limiter.check.side_effect = [(True, 0), (True, 0), (False, 1.2)]
    app.state.agent._executor._rate_limiter = limiter
    with TestClient(app) as c:
        result = ask(c, "Prepare my weekly review", stream)
        assert "Lab prep" in result.text and "partial_delegation" in result.text
        assert "Tool rate limit reached" in result.text
        assert "Wait at least 2 seconds" in result.text
        assert limiter.check.call_count == 3
        if not stream:
            assert [s["status"] for s in result.json()["specialists"]] == [
                "complete",
                "failed",
                "complete",
            ]
        limiter.check.side_effect = None
        limiter.check.return_value = (True, 0)
        assert ask(c, "Prepare my weekly review").json()["interruption_reason"] is None
    engine.generate.assert_not_called()
