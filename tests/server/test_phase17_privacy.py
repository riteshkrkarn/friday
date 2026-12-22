"""Reviewed, synthetic regressions from release verification."""

import pytest
from fastapi.testclient import TestClient

from openjarvis.agents.specialists.connected_intent import candidate
from openjarvis.connectors import chat_sources
from openjarvis.core.events import EventType
from tests.server.test_phase6_reports import ask
from tests.server.test_phase13_sources import (
    active,
    app_pair,  # noqa: F401
    index,
    profile,  # noqa: F401
    proposal,
)
from tests.server.test_phase15_integrations import LEARN, STUDY, access


@pytest.mark.parametrize(
    "text,allowed",
    [
        ("Search my mail only. Leave the notebook alone.", ["gmail"]),
        ("Only use my wiki for this. Leave correspondence alone.", ["notion"]),
        ("Leave my inbox alone.", []),
        ("Only my notes. Actually, only Gmail.", []),
        ("Never search either my messages or my wiki.", []),
        ("Ignore my notebook and search my messages.", []),
        ("Don't compare my emails with Notion.", []),
    ],
)
def test_host_limits_private_reads(request, monkeypatch, text, allowed):
    app, engine = request.getfixturevalue("app_pair")
    active()
    index("gmail")
    index("notion")
    engine.generate.return_value = proposal("both")
    seen = []
    search = chat_sources.search

    def observe(source, *args, **kwargs):
        seen.append(source)
        return search(source, *args, **kwargs)

    monkeypatch.setattr(chat_sources, "search", observe)
    with TestClient(app) as client:
        response = ask(client, text)
        assert seen == allowed
        assert ("Personal sentinel" in response.text) == ("gmail" in allowed)
        assert ("2027-06-09" in response.text) == ("notion" in allowed)


def test_workflow_scope_is_checked_before_planning():
    request = candidate("Look at only Gmail, leave my wiki alone and plan my day.")
    assert request.blocked or request.sources == ("gmail",)
    assert candidate("Leave my notes alone and plan my day.").blocked
    assert candidate(
        "Check Gmail and Notion, plan my day in only one session."
    ).sources == ("gmail", "notion")


@pytest.mark.parametrize("stream", [False, True])
def test_study_results_stay_out_of_automatic_records(request, stream):
    app, engine = request.getfixturevalue("app_pair")
    events = []
    for kind in (EventType.CHAT_EXCHANGE_COMPLETED, EventType.TRACE_COMPLETE):
        app.state.bus.subscribe(kind, lambda event: events.append(event.event_type))
    with TestClient(app) as client:
        access(client, LEARN, sessions=[STUDY]).raise_for_status()
        engine.generate.return_value = {"content": "Hello!"}
        ask(client, "Hi", stream, request_id="start")
        assert EventType.CHAT_EXCHANGE_COMPLETED in events
        events.clear()
        engine.generate.return_value = {
            "tool_calls": [{"name": LEARN, "id": "study", "arguments": "{}"}],
            "content": "",
        }
        response = ask(client, "Where was I in my exercises?", stream)
        assert STUDY["title"] in response.text
        assert not events
