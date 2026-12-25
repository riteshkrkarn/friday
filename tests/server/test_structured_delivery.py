"""Exercise verified delivery answers through JSON and streaming Chat."""

from datetime import datetime, timedelta, timezone
from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient

from friday.tools.calculator import CalculatorTool
from friday.tools.delivery import UNVERIFIED, DeliveryLocationTool, DeliverySnapshot
from tests.release.scoring import decode
from tests.server.test_phase6_reports import ask
from tests.server.test_phase12_catalog import ParcelLookup, app_with, propose

QUESTION = "Where is my shipment qR-451 now?"
ID = "qR-451"


@pytest.fixture(autouse=True)
def profile(tmp_path, monkeypatch):
    monkeypatch.setenv("OPENJARVIS_HOME", str(tmp_path))


def current(tracking):
    return DeliverySnapshot(tracking, ("W",), datetime.now(timezone.utc), complete=True)


def carrier(lookup, name="transit_status"):
    return DeliveryLocationTool(
        name, lookup, {"W": "West terminal"}, max_age=timedelta(minutes=5)
    )


@pytest.mark.parametrize("stream", [True, False])
@pytest.mark.parametrize(
    "question", [QUESTION, "Where did the delivery qR-451 end up?"]
)
def test_dynamic_tool_choice_returns_one_verified_location(stream, question):
    lookup = Mock(side_effect=current)
    tool = carrier(lookup)
    app, engine, _ = app_with(CalculatorTool(), tool, supports_native_tools=True)
    engine.generate.return_value = propose(tool.tool_id, tracking=ID)
    with TestClient(app) as client:
        text = decode(ask(client, question, stream), stream).text
    assert text == "Your package qR-451 is currently at West terminal."
    engine.generate.assert_called_once()
    call = engine.generate.call_args
    assert {f["function"]["name"] for f in call.kwargs["tools"]} == {
        "calculator",
        tool.tool_id,
    }
    assert "network:fetch" in call.args[0][0].text
    assert "West terminal" not in str(call)
    lookup.assert_called_once_with(ID)


@pytest.mark.parametrize(
    "mode", ["wrong", "case", "duplicate", "extra", "batch", "ambiguous"]
)
def test_do_not_send_an_unverified_request(mode):
    lookup = Mock(side_effect=current)
    tool = carrier(lookup)
    tools = [tool, carrier(lookup, "other")] if mode == "ambiguous" else [tool]
    app, engine, _ = app_with(*tools, supports_native_tools=True)
    reply = propose(tool.tool_id, tracking=ID)
    calls = reply["tool_calls"]
    if mode == "batch":
        calls.append(propose(tool.tool_id, tracking=ID)["tool_calls"][0])
    if mode == "duplicate":
        calls[0]["arguments"] = '{"tracking":"X-001","tracking":"qR-451"}'
    if mode in ("case", "wrong"):
        calls[0]["arguments"] = {"tracking": ID.lower() if mode == "case" else "X-001"}
    if mode == "extra":
        calls[0]["arguments"] = {"tracking": ID, "send": True}
    engine.generate.return_value = reply
    with TestClient(app) as client:
        text = decode(ask(client, QUESTION), False).text
    if mode == "ambiguous":
        assert "Which carrier" in text
    else:
        assert text == UNVERIFIED
    lookup.assert_not_called()
    engine.generate.assert_called_once()


@pytest.mark.parametrize("stream", [True, False])
@pytest.mark.parametrize(
    "fault", ["mismatch", "failure", "revoked", "replaced", "flagged"]
)
def test_do_not_relay_bad_or_revoked_evidence(stream, fault, monkeypatch):
    def fetch(tracking):
        if fault == "failure":
            raise OSError("private error")
        if fault == "revoked":
            executor.catalog.set_enabled(tool.tool_id, False)
        if fault == "replaced":
            executor._tools[tool.tool_id] = carrier(lookup)
        return current("XX-123" if fault == "mismatch" else tracking)

    lookup = Mock(side_effect=fetch)
    tool = carrier(lookup)
    if fault == "flagged":
        execute = tool.execute

        def flagged(**kwargs):
            result = execute(**kwargs)
            result.metadata["injection_flagged"] = "high"
            return result

        monkeypatch.setattr(tool, "execute", flagged)

    app, engine, executor = app_with(tool, supports_native_tools=True)
    engine.generate.return_value = propose(tool.tool_id, tracking=ID)
    with TestClient(app) as client:
        text = decode(ask(client, QUESTION, stream), stream).text
    assert text == UNVERIFIED
    lookup.assert_called_once_with(ID)
    engine.generate.assert_called_once()


def test_free_text_cannot_opt_in_by_name_or_metadata():
    tool = ParcelLookup()
    tool.spec.metadata["verified_location"] = True
    app, engine, _ = app_with(tool, supports_native_tools=True)
    engine.generate.side_effect = [
        propose(tracking=ID),
        {"content": "The tool reports Sample depot."},
    ]
    with TestClient(app) as client:
        text = decode(ask(client, QUESTION), False).text
    assert text == "The tool reports Sample depot."
    assert engine.generate.call_count == 2
    assert tool.calls == [{"tracking": ID}]


@pytest.mark.parametrize("context", ["history", "compound", "custom"])
def test_complex_turns_keep_model_interpretation(context):
    tool = carrier(current)
    app, engine, _ = app_with(tool, supports_native_tools=True)
    engine.generate.side_effect = [
        propose(tool.tool_id, tracking=ID),
        {"content": "The latest result says West terminal."},
    ]
    history = []
    question = QUESTION
    if context == "history":
        history = [{"role": "user", "content": "Answer in uppercase."}]
    elif context == "custom":
        history = [{"role": "system", "content": "Answer in uppercase."}]
    else:
        question += " Is that the destination?"
    with TestClient(app) as client:
        text = decode(ask(client, question, history=history), False).text
    assert text == "The latest result says West terminal."
    assert engine.generate.call_count == 2
