from threading import Event
from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient

from openjarvis.agents.specialists import budget
from openjarvis.core.types import ToolResult
from openjarvis.tools.web_search import WebSearchTool
from tests.server.test_phase8_recovery import A, B, body
from tests.server.test_research_checkpoint import _app


@pytest.mark.parametrize("stream", [False, True])
def test_a_stuck_selector_does_not_lose_the_pages_or_poison_next_turn(
    tmp_path, monkeypatch, stream
):
    release = Event()
    engine = MagicMock(engine_id="mock")

    def wait(*args, **kwargs):
        release.wait(10)
        return {"content": "late response"}

    engine.generate.side_effect = wait
    monkeypatch.setattr(budget, "SELECTION_SECONDS", 0.2)
    monkeypatch.setattr(
        WebSearchTool,
        "execute",
        lambda *a, **kw: ToolResult(
            "web_search", "Students eligible. Deadline 2030-02-20."
        ),
    )
    app = _app(str(tmp_path / "db"), engine, 5)
    try:
        with TestClient(app) as client:
            r = client.post(
                "/v1/chat/completions",
                json={**body("Compare internships: " + A + " " + B), "stream": stream},
            )
            assert r.status_code == 200
            assert "partial_delegation" in r.text and "Students eligible" in r.text
            assert "late response" not in r.text
            assert not release.is_set()
            engine.generate.assert_called_once()
            after = client.post(
                "/v1/chat/completions",
                json={**body("Plan my week"), "request_id": "next"},
            )
            assert after.json()["interruption_reason"] is None
    finally:
        release.set()


def test_clock_expiry_and_cleanup(monkeypatch):
    parent = Event()
    executor = MagicMock(_cancel_event=parent)
    with budget.specialist_budget(executor, 0, lambda _: None):
        assert executor._cancel_event.is_set()
    assert executor._cancel_event is parent and not parent.is_set()
    with budget.specialist_budget(executor, None, lambda _: None):
        parent.set()
        assert executor._cancel_event.is_set()


@pytest.mark.parametrize(("timeout", "remaining"), [(5, 4), (300, 298)])
def test_reporting_reserve_scales_with_request_limit(monkeypatch, timeout, remaining):
    from openjarvis.server import routes

    clock = MagicMock()
    clock.monotonic.return_value = 1000
    monkeypatch.setattr(routes, "time", clock)
    assert routes._specialist_deadline(timeout) == 1000 + remaining
