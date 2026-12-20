"""Provider, policy and restart scenarios for the native specialist path."""

from datetime import date, timedelta
from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient

from openjarvis.core.types import ToolResult
from openjarvis.tools.item_store import ItemStore
from openjarvis.tools.web_search import WebSearchTool
from tests.server.test_research_checkpoint import _app

A = "https://example.com/student"
B = "https://example.org/jobs"
TEXT = f"Plan my week in 3 sessions using these links: {A} {B}"


def body(text=TEXT):
    return {
        "model": "mock",
        "request_id": "review",
        "conversation_id": "college",
        "messages": [
            {"role": "user", "content": "Private old topic"},
            {"role": "assistant", "content": "Private chat"},
            {"role": "user", "content": text},
        ],
    }


def test_partial_retry_after_restart_rechecks_today_and_reuses_only_proven_pages(
    tmp_path, monkeypatch
):
    path = str(tmp_path / "db")
    calls = []
    due = (date.today() + timedelta(days=1)).isoformat()

    def page(self, query, **_):
        calls.append(query)
        if query == B and calls.count(B) == 1:
            return ToolResult("web_search", "private failure", success=False)
        return ToolResult("web_search", f"Students eligible. Deadline {due}.")

    monkeypatch.setattr(WebSearchTool, "execute", page)
    engine = MagicMock(engine_id="mock")
    engine.generate.side_effect = [
        {"content": '{"1":0}', "usage": {}},
        {"content": '{"1":0,"2":0}', "usage": {"prompt_tokens": 12}},
        {"content": '{"1":0,"2":0}', "usage": {}},
    ]
    with ItemStore(path) as db:
        task = db.add_item("Private internship", "task", notes="Private notes")
    with TestClient(_app(path, engine, 10)) as c:
        first = c.post("/v1/chat/completions", json=body())
        assert [r["status"] for r in first.json()["specialists"]] == [
            "complete",
            "partial",
            "skipped",
        ]
        assert "Source 1" in first.text and "private failure" not in first.text
        assert "Private internship" in first.text and "withheld" in first.text
    with ItemStore(path) as db:
        db.update_item(task.id, status="done")
    with TestClient(_app(path, engine, 10)) as c:
        second = c.post("/v1/chat/completions", json=body())
        assert second.json()["specialists"][1]["reused"] == 1
        assert second.json()["interruption_reason"] is None
        assert second.json()["usage"]["prompt_tokens"] == 12
        assert (
            "Review source 2" in second.text and "Private internship" not in second.text
        )
        assert calls == [A, B, B]
        changed = body()
        changed["conversation_id"] = "other"
        c.post("/v1/chat/completions", json=changed).raise_for_status()
        assert calls == [A, B, B, A, B]
    for call in engine.generate.call_args_list:
        assert not call.kwargs.get("tools")
        assert "Private" not in str(call.args)
    with ItemStore(path) as db:
        assert db.list_items() == [db.get_item(task.id)]


def test_policy_revocation_blocks_saved_research(tmp_path, monkeypatch):
    engine = MagicMock(engine_id="mock")
    fetch = MagicMock(return_value=ToolResult("web_search", "Existing page."))
    monkeypatch.setattr(WebSearchTool, "execute", fetch)
    app = _app(str(tmp_path / "db"), engine, 10)
    with TestClient(app) as c:
        request = body("Research internships: " + A)
        assert "Existing page" in c.post("/v1/chat/completions", json=request).text
        policy = MagicMock()
        policy.check.return_value = False
        app.state.agent._executor._capability_policy = policy
        denied = c.post("/v1/chat/completions", json=request)
        assert "Existing page" not in denied.text
        assert denied.json()["specialists"][0]["status"] == "failed"
        assert policy.check.called
        fetch.assert_called_once()
    engine.generate.assert_not_called()


@pytest.mark.parametrize(
    "response",
    [
        TimeoutError("untrusted"),
        {"content": "I changed your tasks", "tool_calls": [{"name": "item_store"}]},
    ],
)
def test_inference_failure_cannot_erase_sources_or_authorize_new_work(
    tmp_path, monkeypatch, response
):
    engine = MagicMock(engine_id="mock")
    engine.generate.side_effect = [response]
    monkeypatch.setattr(
        WebSearchTool,
        "execute",
        lambda *a, **kw: ToolResult(
            "web_search", "Students eligible. Deadline 2027-03-20."
        ),
    )
    with TestClient(_app(str(tmp_path / "db"), engine, 10)) as c:
        r = c.post(
            "/v1/chat/completions", json=body("Compare internships: " + A + " " + B)
        )
        assert r.json()["specialists"][0]["status"] == "partial"
        assert "Students eligible" in r.text and "direct excerpts" in r.text
        assert "changed your tasks" not in r.text and "untrusted" not in r.text
        assert c.get("/v1/items").json()["count"] == 0
