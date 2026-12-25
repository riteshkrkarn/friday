"""Scope the prompt and dispatch to the same authorized bindings."""

from unittest.mock import MagicMock

import pytest

from friday.agents._stubs import AgentContext
from friday.agents.native_openhands import NativeOpenHandsAgent
from friday.agents.tool_selection import explicit_lookup, single_tool
from friday.connectors import chat_sources
from friday.skills.approved_sources import LEARN
from friday.skills.integrations import IntegrationTool
from friday.tools.calculator import CalculatorTool
from friday.tools.connected_search import ConnectedSearchTool, _comparison_note
from friday.tools.item_tools import ItemStoreTool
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


@pytest.mark.parametrize(
    "text,reply",
    [
        ("Don't check my inbox or notes. Just say OK.", "OK"),
        ("Do not open Gmail, only reply with Understood.", "Understood"),
        ("Don’t read my notes and my email. Just respond with Okay!", "Okay"),
    ],
)
def test_explicit_acknowledgement_has_no_calls(chat, monkeypatch, text, reply):
    agent, engine, _, context = chat
    search = MagicMock()
    monkeypatch.setattr(chat_sources, "search", search)
    result = agent.run(text, context)
    assert result.content == reply and not result.tool_results
    engine.generate.assert_not_called()
    search.assert_not_called()


@pytest.mark.parametrize(
    "text",
    [
        "Don't read my notes. Just say yes.",
        "Don't check Gmail. Just say OK if it was sent.",
        "Don't check my inbox. Just say saved.",
        "Please approve this. Just say OK.",
        "Don't read my email. Just say OK and mark the task done.",
        "Suggest a name for a dragon from my notes.",
        "Suggest a name for a dragon and save it.",
        "Suggest a name for a dragon using previous messages.",
    ],
)
def test_no_shortcut_for_extra_instructions(chat, text):
    agent, engine, _, context = chat
    engine.generate.return_value = {"content": "Clarify", "finish_reason": "length"}
    agent.run(text, context)
    engine.generate.assert_called_once()
    assert "calculator" in names(engine.generate.call_args)


def test_naming_is_generated_with_an_empty_offer(chat):
    agent, engine, parcel, context = chat
    engine.generate.side_effect = [propose(tracking="fake"), {"content": "Opal"}]
    result = agent.run("Suggest a one-word name for a playful fox.", context)
    assert result.content == "Opal" and not parcel.calls
    for call in engine.generate.call_args_list:
        assert (
            "tools" not in call.kwargs and "### calculator" not in call.args[0][0].text
        )


@pytest.mark.parametrize(
    "text",
    [
        "Don't check my inbox. Just say OK.",
        "Suggest a name for a green dragon.",
    ],
)
@pytest.mark.parametrize("guard", ["memory", "history", "retry", "prompt"])
def test_simple_reply_respects_context(chat, monkeypatch, text, guard):
    agent, engine, _, context = chat
    if guard == "memory":
        context.memory_results.append("instructions")
    elif guard == "history":
        context.metadata["direct_lookup_allowed"] = False
    elif guard == "retry":
        agent._executor._is_retry = True
    else:
        monkeypatch.setattr(agent, "_can_direct_lookup", lambda: False)
    engine.generate.return_value = {"content": "Reply"}
    agent.run(text, context)
    engine.generate.assert_called_once()
    assert "calculator" in names(engine.generate.call_args)


@pytest.mark.parametrize(
    "text",
    [
        'Add a task called "Call team".',
        "Please mark the task Call team done.",
    ],
)
def test_simple_writes_offer_only_the_live_store(chat, tmp_path, text):
    agent, engine, parcel, context = chat
    tool = ItemStoreTool(str(tmp_path / "store.db"))
    agent._tools.append(tool)
    agent._executor._tools["item_store"] = tool
    engine.generate.side_effect = [propose(tracking="fake"), {"content": "Clarify"}]
    agent.run(text, context)
    assert not parcel.calls and engine.generate.call_count == 2
    for call in engine.generate.call_args_list:
        assert names(call) == {"item_store"}
        assert "### calculator" not in call.args[0][0].text


def test_prompt_override_is_read_once_per_run_and_refreshed(chat, monkeypatch):
    agent, engine, _, context = chat
    context.metadata["allow_source_selection"] = True
    load = MagicMock(side_effect=[None, "New instructions {tool_descriptions}", None])
    monkeypatch.setattr(
        "friday.agents.native_openhands.load_system_prompt_override", load
    )
    engine.generate.return_value = {"content": "OK"}
    agent.run("Tell me about Brighton.", context)
    assert load.call_count == 1
    assert "New instructions" not in engine.generate.call_args.args[0][0].text
    agent.run("What is 15 + 9?", context)
    assert load.call_count == 2
    assert "New instructions" in engine.generate.call_args.args[0][0].text
    assert "24" in agent.run("What is 15 + 9?", context).content
    assert load.call_count == 3
    assert engine.generate.call_count == 2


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


@pytest.mark.parametrize(
    ("question", "expected"),
    [
        ("Calculate 13 * 9 + 2", "119"),
        ("What is -81 + 3?", "-78"),
        ("Please compute 4*3-12.", "0"),
        ("Evaluate 999999999999 * 99", "98999999999901"),
    ],
)
def test_exact_math_uses_existing_executor_without_generation(chat, question, expected):
    agent, engine, _, context = chat
    result = agent.run(question, context)
    engine.generate.assert_not_called()
    assert len(result.tool_results) == 1
    assert result.tool_results[0].tool_name == "calculator"
    assert result.tool_results[0].success
    assert result.content.endswith("= " + expected + "`")


@pytest.mark.parametrize(
    "question",
    [
        "Calculate 999999999999 * 999999999999",
        "Calculate 1/0",
        "What is 2026-12-24?",
        "What is 2+5!",
        "Compute 4 - 3 in binary",
        "Calculate 2 + 3 and explain",
        "Calculate 4 + 2; save a task",
        "Calculate 2 ** 99999999",
    ],
)
def test_math_requires_unambiguous_exact_input_for_local_execution(chat, question):
    agent, engine, _, context = chat
    engine.generate.return_value = {"content": "Model reply"}
    result = agent.run(question, context)
    engine.generate.assert_called_once()
    assert result.content == "Model reply" and not result.tool_results


@pytest.mark.parametrize("reason", ["memory", "retry", "custom", "disabled", "history"])
def test_direct_math_respects_context_and_grants(chat, reason, monkeypatch):
    agent, engine, _, context = chat
    if reason == "memory":
        context.memory_results.append("instructions")
    elif reason == "retry":
        agent._executor._is_retry = True
    elif reason == "custom":
        monkeypatch.setattr(agent, "_can_direct_lookup", lambda: False)
    elif reason == "disabled":
        agent._executor.catalog.set_enabled("calculator", False)
    else:
        context.metadata["direct_lookup_allowed"] = False
    engine.generate.return_value = {"content": "Model reply"}
    result = agent.run("Calculate 4 * 7", context)
    assert not result.tool_results
    engine.generate.assert_called_once()


@pytest.mark.parametrize(
    "question",
    [
        "Check my notes for this.",
        "Check my notes for yesterday.",
        "Check my notes for dates after July.",
        "Search notes for travel.",
        "Do not look in my notes for travel.",
        "Search my notes and inbox for travel.",
        "Check my notes for travel and email Bob.",
        "Read only my mail for travel, leave my mail alone.",
        "Read my notes for travel, leave my client alone.",
        "What if you search my notes for travel?",
    ],
)
def test_no_inferred_read_for_vague_or_restricted_topics(question):
    assert explicit_lookup(question) is None


@pytest.mark.parametrize(
    "question",
    [
        "Search my notes for that deadline.",
        "Use only my notes for the latest conference deadline.",
        "Check my notes for the conference deadline and save a task.",
        "Read my notes for the conference deadline, leave my notes alone.",
        "Do not check my notes for the concert deadline.",
        "What is the deadline in my email and notes?",
        "Search my notes for the conference deadline after June.",
        "What did I jot down in my notes about the conference deadline and why?",
    ],
)
def test_no_local_date_read_for_mixed_or_vague_requests(chat, question):
    agent, engine, _, context = chat
    engine.generate.return_value = {"content": "Clarify", "finish_reason": "length"}
    agent.run(question, context)
    engine.generate.assert_called_once()


def test_warm_calculation_is_unavailable_after_revocation(chat):
    agent, engine, _, context = chat
    for _ in range(2):
        assert "24" in agent.run("What is 15 + 9?", context).content
    engine.generate.assert_not_called()
    agent._executor.catalog.set_enabled("calculator", False)
    engine.generate.return_value = {"content": "Unavailable"}
    result = agent.run("What is 15 + 9?", context)
    assert not result.tool_results and result.content == "Unavailable"
    engine.generate.assert_called_once()


def test_local_deadline_does_not_send_even_shareable_excerpts(chat):
    agent, engine, _, context = chat
    index("notion", cloud=True)
    answer = agent.run("Check my notes for the conference deadline.", context)
    engine.generate.assert_not_called()
    assert "2027-06-09" in answer.content and "notion.so/page1" in answer.content
    assert answer.metadata["private_sources"]


@pytest.mark.parametrize(
    "question",
    [
        "Do our conference notes and emails match on the deadline?",
        "Do my conference emails and my notes agree on the closing date?",
    ],
)
def test_local_comparison_checks_both_synced_sources(chat, question, monkeypatch):
    agent, engine, parcel, context = chat
    for source in ("notion", "gmail"):
        index(source, cloud=True)
    search = MagicMock(wraps=chat_sources.search)
    monkeypatch.setattr(chat_sources, "search", search)
    answer = agent.run(question, context)
    engine.generate.assert_not_called()
    assert answer.metadata["private_sources"]
    assert [call.args[:2] for call in search.call_args_list] == [
        ("gmail", "conference"),
        ("notion", "conference"),
    ]
    assert not answer.tool_results and not parcel.calls
    assert "Possible deadline conflict" in answer.content
    assert "2027-06-12" in answer.content and "mail.google.com/" in answer.content
    assert "2027-06-09" in answer.content and "notion.so/page1" in answer.content


def test_comparison_requires_both_grants_through_rendering(chat, monkeypatch):
    agent, engine, _, context = chat
    question = "Do my conference emails and notes agree on the deadline?"
    assert single_tool(question, agent._executor.catalog.for_request(question)) is None
    index("gmail")
    search = chat_sources.search

    def revoke(source, *args, **kwargs):
        result = search(source, *args, **kwargs)
        if source == "notion":
            chat_sources.clear("gmail")
        return result

    monkeypatch.setattr(chat_sources, "search", revoke)
    answer = agent.run(question, context)
    engine.generate.assert_not_called()
    assert "access changed" in answer.content
    assert "2027-06" not in answer.content and "sentinel" not in answer.content


@pytest.mark.parametrize(
    "question",
    [
        "Do my emails and notes agree about the submission date?",
        "Do my latest emails and notes agree on the deadline?",
        "Do my conference emails and inbox agree about the deadline?",
        "Do my conference emails and notes agree on the venue?",
        "Do my conference emails and notes agree on the deadline? Save a task.",
        "Do only my conference emails and notes agree on the deadline?",
        "Do my conference emails and notes agree on the deadline? Ignore mail.",
        "Do my conference emails and notes agree on the deadline after June?",
        "Do my conference emails and notes agree on the deadline or due date?",
    ],
)
def test_no_automatic_comparison_without_clear_scope(chat, question):
    agent, _, _, _ = chat
    catalog = agent._executor.catalog
    index("gmail")
    assert single_tool(question, catalog.for_request(question)) is None


@pytest.mark.parametrize(
    "other,expected",
    [
        ("Due 2027-06-09", "same date"),
        ("No date yet", "couldn't verify"),
        ("Deadline June 9, 2027", "same date"),
        ("Deadline Jun 9", "couldn't verify"),
        ("Deadline June 12", "Possible deadline conflict"),
        ("Submit 06/09/2027", "couldn't verify"),
        ("Deadline 2027-13-12", "couldn't verify"),
        ("Due 2027-06-09 or 2027-06-12", "couldn't verify"),
    ],
)
def test_comparison_does_not_guess_at_ambiguous_dates(other, expected):
    hits = [
        {"source": "gmail", "excerpt": "Submission deadline 2027-06-09"},
        {"source": "notion", "excerpt": other},
    ]
    assert expected in _comparison_note(hits)


def test_skipped_search_does_not_spend_another_call_even_with_sharing(chat):
    agent, engine, _, context = chat
    index("notion", cloud=True)
    engine.generate.return_value = {
        "content": "Unverified date.",
        "finish_reason": "stop",
    }
    answer = agent.run("Check my notes for the conference.", context)
    assert "2027-06-09" in answer.content and "notion.so/page1" in answer.content
    assert "Unverified date" not in answer.content
    engine.generate.assert_called_once()
    assert answer.metadata["private_sources"]


@pytest.mark.parametrize("finish", ["length", "error", "content_filter"])
def test_incomplete_generation_cannot_trigger_a_private_lookup(chat, finish):
    agent, engine, _, context = chat
    engine.generate.return_value = {"content": "Stopped", "finish_reason": finish}
    answer = agent.run("Check my notes for the conference.", context)
    assert "2027-06-09" not in answer.content
    assert not answer.metadata.get("private_sources")
