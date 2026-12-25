"""Scope the server's product help without changing permissions or retry identity."""

import pytest
from fastapi.testclient import TestClient

from friday.server.capabilities import (
    capability_instructions,
    capability_snapshot,
    describe_workflows,
)
from tests.server.test_phase6_reports import ask
from tests.server.test_phase12_catalog import ParcelLookup, app_with

NAME = "Invent a short name for a cheerful blue octopus."
DIRECTORY = "Product features accessible elsewhere"


@pytest.fixture(autouse=True)
def fresh_profile(tmp_path, monkeypatch):
    monkeypatch.setenv("OPENJARVIS_HOME", str(tmp_path))


def test_optional_directory_keeps_the_runtime_rules():
    app, _, _ = app_with(ParcelLookup(), supports_native_tools=True)
    snapshot = capability_snapshot(app)
    full = capability_instructions(snapshot)
    short = capability_instructions(snapshot, include_directory=False)
    assert describe_workflows(snapshot, include_tools=False) in full
    assert "Product features accessible elsewhere" in full
    assert "Product features accessible elsewhere" not in short
    assert "Elsewhere in Friday" not in short
    assert short == (
        full[: full.index("**")]
        + full[full.index("A reminder preview") : full.index("Product features")]
        + full[full.index("Connected sources, email") :]
    )
    for rule in (
        "credentials or permission",
        "Use only the current tool list",
        "A reminder preview sends nothing",
        "do not claim they are connected without evidence",
        "unless its tool result confirms success",
    ):
        assert rule in short


def test_non_native_and_retry_descriptions_stay_complete():
    app, _, _ = app_with(ParcelLookup(), supports_native_tools=True)
    snapshot = capability_snapshot(app)
    stable = {key: value for key, value in snapshot.items() if key != "workflows"}
    for description in (stable, {**snapshot, "agent": "custom"}):
        full = capability_instructions(description)
        assert "dispatch_board" in full
        assert "Product features accessible elsewhere" in full
        assert capability_instructions(description, include_directory=False) == full


@pytest.mark.parametrize("stream", [False, True])
def test_standalone_naming_keeps_the_question_and_rules(stream):
    tool = ParcelLookup()
    app, engine, _ = app_with(tool, supports_native_tools=True)
    engine.generate.return_value = {"content": "Azure"}
    with TestClient(app) as client:
        response = ask(client, NAME, stream)
        assert "Azure" in response.text
    engine.generate.assert_called_once()
    call = engine.generate.call_args
    system, user = call.args[0]
    assert DIRECTORY not in system.text
    assert "Use only the current tool list" in system.text
    assert "unless its tool result confirms success" in system.text
    assert "Never use public search to look up private records" in system.text
    assert user.text == NAME and not call.kwargs.get("tools") and not tool.calls


@pytest.mark.parametrize(
    "guard", ["history", "mixed", "settings", "override", "non_native", "retry"]
)
def test_general_chat_keeps_the_full_directory(guard, monkeypatch):
    app, engine, _ = app_with(
        ParcelLookup(), supports_native_tools=guard != "non_native"
    )
    text, history = NAME, []
    if guard == "history":
        history = [{"role": "user", "content": "I am looking at your settings."}]
    elif guard == "mixed":
        text = "Suggest a name for a dragon and save it."
    elif guard == "settings":
        text = "Could you explain how your reminder settings work?"
    elif guard == "override":
        monkeypatch.setattr(
            "friday.agents.native_openhands.load_system_prompt_override",
            lambda *args: "Custom instructions",
        )
    elif guard == "retry":
        monkeypatch.setattr(
            "friday.tools.item_store.ItemStore.begin_chat_attempt", lambda *args: True
        )
    engine.generate.return_value = {"content": "Azure"}
    with TestClient(app) as client:
        ask(client, text, history=history)
    system = engine.generate.call_args.args[0][0].text
    assert DIRECTORY in system
    if guard == "override":
        assert "Custom instructions" in system


def test_custom_instructions_are_never_substituted():
    app, engine, _ = app_with(ParcelLookup(), supports_native_tools=True)
    engine.generate.return_value = {"content": "Azure"}
    with TestClient(app) as client:
        ask(client, NAME, history=[{"role": "system", "content": "Use French."}])
    system = engine.generate.call_args.args[0][0].text
    assert "Use French." in system
    assert "Friday runtime capabilities" not in system
