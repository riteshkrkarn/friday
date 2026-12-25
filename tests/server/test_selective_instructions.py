"""Scope the server's product help without changing permissions or retry identity."""

import pytest
from fastapi.testclient import TestClient

from friday.agents.tool_selection import standalone_delivery_location
from friday.engine._base import estimate_prompt_tokens
from friday.server.capabilities import (
    capability_instructions,
    capability_snapshot,
    describe_workflows,
)
from friday.tools.calculator import CalculatorTool
from tests.release.scoring import decode
from tests.server.test_phase6_reports import ask
from tests.server.test_phase12_catalog import ParcelLookup, app_with, propose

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
@pytest.mark.parametrize(
    "question,reply",
    [
        (NAME, "Azure"),
        ("Please suggest a one-word nickname for a sleepy arctic fox.", "Frostnap"),
        ("Give me one funny name for a pirate parrot!", "Captain Squawk"),
        ("Invent a fictional name for an underwater city.", "Pearl Haven"),
    ],
)
def test_standalone_naming_keeps_the_question_and_rules(stream, question, reply):
    tool = ParcelLookup()
    app, engine, _ = app_with(tool, supports_native_tools=True)
    engine.generate.return_value = {"content": reply}
    with TestClient(app) as client:
        response = ask(client, question, stream)
        assert decode(response, stream).text == reply
    engine.generate.assert_called_once()
    call = engine.generate.call_args
    system, user = call.args[0]
    assert DIRECTORY not in system.text
    assert "Use only the current tool list" in system.text
    assert "unless its tool result confirms success" in system.text
    assert "Never use public search to look up private records" in system.text
    assert "Return only the name" in system.text
    assert "exactly one word" in system.text
    assert "## How to use tools" not in system.text
    assert "Action Input:" not in system.text
    # Phase 5's projected budget includes both the system and user messages.
    assert estimate_prompt_tokens(call.args[0]) <= 515
    assert user.text == question and not call.kwargs.get("tools") and not tool.calls


def test_compact_prompt_cannot_enable_tools_on_a_later_step():
    delivery = ParcelLookup()
    app, engine, _ = app_with(delivery, supports_native_tools=True)
    engine.generate.side_effect = [propose(tracking="P-123"), {"content": "Azure"}]
    with TestClient(app) as client:
        ask(client, NAME)
    assert not delivery.calls
    assert engine.generate.call_count == 2
    for call in engine.generate.call_args_list:
        assert not call.kwargs.get("tools")
        assert "Return only the name" in call.args[0][0].text


@pytest.mark.parametrize(
    "question",
    [
        "Suggest three names for a playful fox.",
        "Invent a nickname for a fox and explain it.",
        "Suggest a name for a fox from my notes.",
        "Suggest a name for a fox based on our last chat.",
        "Suggest a name for a fox. Then email it.",
        "Write a poem about a playful fox.",
    ],
)
def test_other_creative_requests_keep_general_instructions(question):
    app, engine, _ = app_with(ParcelLookup(), supports_native_tools=True)
    engine.generate.return_value = {"content": "What style would you like?"}
    with TestClient(app) as client:
        ask(client, question)
    call = engine.generate.call_args
    assert DIRECTORY in call.args[0][0].text
    assert "## How to use tools" in call.args[0][0].text
    assert call.args[0][-1].text == question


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
    assert "Return only the name" not in system
    if guard == "override":
        assert "Custom instructions" in system


def test_custom_instructions_are_never_substituted():
    app, engine, _ = app_with(ParcelLookup(), supports_native_tools=True)
    engine.generate.return_value = {"content": "Azure"}
    with TestClient(app) as client:
        ask(client, NAME, history=[{"role": "system", "content": "Use French."}])
    system = engine.generate.call_args.args[0][0].text
    assert "Use French." in system
    assert "Return only the name" not in system
    assert "Friday runtime capabilities" not in system


@pytest.mark.parametrize(
    "text",
    [
        "Where did my package P-821 end up?",
        "Where is the shipment Z5K-90 now?",
        "Where is my delivery 937406?",
        "WHERE IS PARCEL K7R2?",
    ],
)
def test_clear_location_questions(text):
    assert standalone_delivery_location(text)


@pytest.mark.parametrize(
    "text",
    [
        "Where is my package?",
        "Where is my shipment tracking?",
        "Where is my delivery setup?",
        "Where is the package settings page?",
        "Where is my parcel A123 and B456?",
        "Where is my parcel A123? Email the answer.",
        "Where did my package A123 end up if I enabled tracking?",
        "Where is my parcel A123 in Friday?",
        "Where is my parcel A123\nand how do I enable tracking?",
        "Don't check my parcel A123.",
        "Can you track my parcel A123?",
    ],
)
def test_contextual_and_ambiguous_requests_keep_product_help(text):
    assert not standalone_delivery_location(text)


@pytest.mark.parametrize("stream", [False, True])
def test_delivery_keeps_every_offer_and_the_exact_result(stream):
    delivery = ParcelLookup()
    app, engine, _ = app_with(CalculatorTool(), delivery, supports_native_tools=True)
    engine.generate.side_effect = [
        propose(tracking="QP-482"),
        {"content": "Your shipment is at Sample depot."},
    ]
    with TestClient(app) as client:
        response = ask(client, "Where is my shipment QP-482?", stream)
    assert "Sample depot" in response.text
    assert delivery.calls == [{"tracking": "QP-482"}]
    first, second = engine.generate.call_args_list
    for call in (first, second):
        system = call.args[0][0].text
        assert DIRECTORY not in system
        assert "## How to use tools" in system
        assert "Return only the name" not in system
        assert "network:fetch" in system and "delivery_service" in system
        assert "Never claim success after failure" in system
        functions = {t["function"]["name"]: t["function"] for t in call.kwargs["tools"]}
        assert set(functions) == {"calculator", delivery.spec.name}
        assert functions[delivery.spec.name]["parameters"] == delivery.spec.parameters
    assert first.kwargs["tools"] == second.kwargs["tools"]
    assert second.args[0][-1].text == "Sample depot"


def test_location_followup_retains_history_and_product_help():
    app, engine, _ = app_with(ParcelLookup(), supports_native_tools=True)
    engine.generate.return_value = {"content": "Please clarify."}
    with TestClient(app) as client:
        ask(
            client,
            "Where is my package QP-482?",
            history=[{"role": "user", "content": "Tell me about Friday's setup."}],
        )
    messages = engine.generate.call_args.args[0]
    assert DIRECTORY in messages[0].text
    assert any("Friday's setup" in message.text for message in messages)
