"""Scope the prompt and dispatch to the same authorized bindings."""

from unittest.mock import MagicMock

import pytest

from friday.agents._stubs import AgentContext
from friday.agents.native_openhands import NativeOpenHandsAgent
from friday.agents.tool_selection import single_tool
from friday.skills.approved_sources import LEARN
from friday.skills.integrations import IntegrationTool
from friday.tools.calculator import CalculatorTool
from friday.tools.connected_search import ConnectedSearchTool
from tests.server.test_phase12_catalog import ParcelLookup, propose
from tests.server.test_phase13_sources import active, index, isolated_profile, proposal


@pytest.fixture
def chat(tmp_path, monkeypatch):
    isolated_profile(tmp_path, monkeypatch)
    active()
    index("notion")
    parcel = ParcelLookup()
    engine = MagicMock(engine_id="mock", supports_native_tools=True)
    agent = NativeOpenHandsAgent(
        engine, "mock", tools=[CalculatorTool(), parcel, ConnectedSearchTool()]
    )
    context = AgentContext(metadata={"direct_lookup_allowed": True})
    return agent, engine, parcel, context


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Search my notes for orchestra rehearsal", "connected_search"),
        ("When is the event in my concert notes?", "connected_search"),
        ("Check only my notes for travel, leave my inbox alone.", "connected_search"),
        ("Based on my last practice sessions, what should I study next?", LEARN),
        ("What question is still open from my learning session?", LEARN),
        ("Please calculate 8 * 5 - 7", "calculator"),
        ("What is 15 + 9?", "calculator"),
        ("What should I study next?", None),
        ("Don't check my notes for rehearsal.", None),
        ("Check my notes and email for tickets", None),
        ("Check my notes for tickets and save a task", None),
        ("Use my notes for tickets, then send a reply", None),
        ("Search my notes for a plan", None),
        ("What is 15 + 9? Explain the steps.", None),
        ("Calculate 2 ** 100000000", None),
        ("Compute 2 + 2 in my spreadsheet", None),
        ("Read my email for concert tickets", None),  # disconnected
        ("Where is my parcel?", None),
    ],
)
def test_selects_only_unambiguous_available_tools(chat, text, expected):
    agent, _, _, _ = chat
    tool = IntegrationTool(LEARN, agent._executor)
    tool.verified = True
    agent._tools.append(tool)
    agent._executor._tools[LEARN] = tool
    entries = agent._executor.catalog.for_request(text)
    selected = single_tool(text, entries)
    assert (selected.spec.name if selected else None) == expected


def names(call):
    return {item["function"]["name"] for item in call.kwargs["tools"]}


def test_offer_does_not_expand_on_later_turns_or_leak_between_requests(chat):
    agent, engine, parcel, context = chat
    engine.generate.side_effect = [
        propose(tracking="fake"),
        proposal("notion", query="conference"),
        {"content": "Can you clarify?"},
    ]
    result = agent.run("Search my notes for the conference", context)
    assert "2027-06-09" in result.content and not parcel.calls
    assert engine.generate.call_count == 2
    for call in engine.generate.call_args_list:
        assert names(call) == {"connected_search"}
        prompt = call.args[0][0].text
        assert "### connected_search" in prompt and "### dispatch_board" not in prompt
        assert "Required permissions" in prompt and "Data destination" in prompt
    agent.run("Where is my parcel?", context)
    assert "dispatch_board" in names(engine.generate.call_args)


@pytest.mark.parametrize("reason", ["history", "memory", "retry", "custom", "legacy"])
def test_full_offer_when_other_instructions_may_matter(chat, reason, monkeypatch):
    agent, engine, _, context = chat
    if reason == "history":
        context.metadata["direct_lookup_allowed"] = False
    elif reason == "memory":
        context.memory_results.append("prior information")
    elif reason == "retry":
        agent._executor._is_retry = True
    elif reason == "custom":
        monkeypatch.setattr(
            "friday.agents.native_openhands.load_system_prompt_override",
            lambda _: "Custom {tool_descriptions}",
        )
    else:
        agent._native_tools = False
    authorized = {e.spec.name for e in agent._executor.catalog.entries(session=True)}
    assert {"calculator", "connected_search"} <= authorized
    if reason == "retry":
        assert "dispatch_board" not in authorized
    engine.generate.return_value = proposal("notion")
    agent.run("Search my notes for the conference", context)
    assert names(engine.generate.call_args) == authorized


def test_a_revoked_tool_is_not_executed_after_selection(chat):
    agent, engine, _, context = chat

    def revoke(*args, **kwargs):
        agent._executor.catalog.set_enabled("connected_search", False)
        return proposal("notion")

    engine.generate.side_effect = revoke
    result = agent.run("Search my notes for the conference", context)
    assert "2027-06-09" not in result.content
    assert not any(t.success for t in result.tool_results)
    assert engine.generate.call_count == 1
