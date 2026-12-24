"""Long conversations retain evidence and trusted boundaries in a smaller prompt."""

from copy import deepcopy
from unittest.mock import MagicMock

import pytest

from friday.agents._stubs import AgentContext
from friday.agents.history_selection import select_history
from friday.agents.native_openhands import NativeOpenHandsAgent
from friday.core.types import Message, Role, ToolCall
from friday.tools.item_store import ItemStore
from friday.tools.item_tools import ItemStoreTool
from tests.release.long_chat import (
    QUESTION,
    REFERENCE,
    compact_transcript,
    grade,
    transcript,
)


def conversation():
    context = AgentContext()
    for row in transcript()[:-1]:
        context.conversation.add(Message(Role(row["role"]), row["content"]))
    return context


def prompt(question=QUESTION):
    prior = conversation().conversation.messages
    messages = [
        Message(Role.SYSTEM, "Base instructions"),
        *prior,
        Message(Role.USER, question),
    ]
    return messages, {id(m): n for n, m in enumerate(prior, 1)}


def test_select_whole_pairs_preserving_order_numbers_and_immutable_input():
    messages, positions = prompt()
    original = deepcopy(messages)
    selected = select_history(messages, positions)
    assert messages == original
    assert len(selected) < len(messages) // 2
    assert selected[-1] is messages[-1]
    assert selected[0].text.startswith("Base instructions")
    assert "conversation_history" in selected[0].text
    assert "mint compass" not in selected[0].text
    order = [positions[id(m)] for m in selected[1:-1]]
    assert order == sorted(order)
    assert all(a % 2 and a + 1 == b for a, b in zip(order[::2], order[1::2]))
    for expected in ("vertical bar", "mint compass", "Cedar Annex", "14:35"):
        assert any(expected in m.text for m in selected[1:-1])
    assert all("history exhibit" not in m.text for m in selected)


def test_adapt_to_cost_with_the_same_number_of_turns():
    rows = compact_transcript()
    messages = [
        Message(Role.SYSTEM, "Base instructions"),
        *(Message(Role(m["role"]), m["content"]) for m in rows),
    ]
    positions = {id(m): i for i, m in enumerate(messages[1:-1], 1)}
    view = select_history(messages, positions)
    assert len(view) < len(messages)
    for marker in ("vertical bar", "mint compass", "Cedar Annex", "14:35"):
        assert any(marker in m.text for m in view[1:-1])
    assert view[-1] is messages[-1]
    for message in messages[3:11]:
        message.content = "Short unrelated aside."
    assert select_history(messages, positions) is messages


def test_compact_history_keeps_unrelated_constraints():
    rows = compact_transcript()
    messages = [Message(Role.SYSTEM, "Instructions")]
    messages.extend(Message(Role(m["role"]), m["content"]) for m in rows)
    positions = {id(m): i for i, m in enumerate(messages[1:-1], 1)}
    messages[7].content = "Never mention the guest list."
    messages[6].content *= 4
    view = select_history(messages, positions)
    assert len(view) < len(messages)
    assert messages[7] in view and messages[8] in view


@pytest.mark.parametrize(
    ("query", "evidence"),
    [
        ("Who offered to help the orchard group?", "seasonal fruit"),
        ("Where could the bird guides for the nature trail go?", "park rangers"),
        ("What did we discuss for the history exhibit?", "old bridges"),
        ("How could we introduce pottery?", "ceramics team"),
    ],
)
def test_the_question_changes_which_middle_exchanges_survive(query, evidence):
    messages, positions = prompt(query)
    selected = select_history(messages, positions)
    assert len(selected) < len(messages)
    assert any(evidence in m.text for m in selected)
    assert any("Cedar Annex" in m.text for m in selected)


@pytest.mark.parametrize(
    ("update", "follow_up"),
    [
        ("Rina is unavailable. Leon will lead.", None),
        ("Rina and Jules picked the courtyard.", None),
        ("Back to Jules for a moment.", "She settled on the courtyard."),
        ("The auditorium lost power. The courtyard it is.", None),
    ],
)
def test_indirect_changes_follow_details_in_a_matched_answer(update, follow_up):
    messages, positions = prompt("Who is running the robotics seminar and where?")
    messages[5].content = "How is the robotics seminar coming along?"
    messages[6].content = "Rina and Jules offered to lead in the auditorium."
    messages[21].content = update
    if follow_up:
        messages[23].content = follow_up
    selected = select_history(messages, positions)
    assert len(selected) < len(messages)
    assert messages[21] in selected and messages[22] in selected
    if follow_up:
        assert messages[23] in selected and messages[24] in selected
    assert update not in selected[0].text


def test_updates_do_not_expand_backwards_or_recruit_unrelated_topics():
    messages, positions = prompt("Where is the robotics seminar?")
    messages[9].content = "The auditorium is closed for repairs."
    messages[17].content = "The robotics seminar will be in the auditorium."
    messages[27].content = "The auditorium is unavailable. We settled on the courtyard."
    messages[33].content = "The courtyard is closed for the choir rehearsal."
    messages[37].content = "Does the auditorium have a lift?"
    selected = select_history(messages, positions)
    assert messages[27] in selected
    for i in (9, 33, 37):
        assert messages[i] not in selected


@pytest.mark.parametrize(
    "query",
    [
        "Summarize the whole conversation about Lantern.",
        "Compare Lantern with the other activities.",
        "What was the first event before Lantern?",
        "Which Lantern item was fourth?",
        "What was the Lantern phrase in your earlier response?",
        "What did the last Lantern message say?",
        "What was the Lantern detail in message 17?",
        "How do I update the Lantern workshop?",
        "What did the archive team offer?",  # possible action verb
        "Delete Lantern.",
        "What did we decide?",
        "Where is the telescope?",
        "Continue.",
    ],
)
def test_no_selection_for_broad_unmatched_or_action_requests(query):
    messages, positions = prompt(query)
    assert select_history(messages, positions) is messages


@pytest.mark.parametrize(
    "kind", ["tool", "call", "image", "attachment", "reset", "example", "short"]
)
def test_nonstandard_or_short_history_keeps_the_existing_path(kind):
    messages, positions = prompt()
    if kind == "tool":
        messages[8].role = Role.TOOL
        messages[8].tool_call_id = "call"
    elif kind == "call":
        messages[8].tool_calls = [ToolCall("call", "calculator", "{}")]
    elif kind == "image":
        messages[7].images = ["image"]
    elif kind == "attachment":
        messages[-1].images = ["image"]
    elif kind == "reset":
        messages[7].content = "New topic. Switch to music."
    elif kind == "example":
        messages.insert(-1, Message(Role.USER, "Example"))
    else:
        messages = [*messages[:7], messages[-1]]
        positions = {id(m): n for n, m in enumerate(messages[1:-1], 1)}
    assert select_history(messages, positions) is messages


def test_constraints_ids_and_citations_stay_in_their_original_roles():
    messages, positions = prompt()
    messages[15].content = "Never share our draft."
    messages[18].content = "Verified at https://example.test/evidence"
    messages[20].content = "Review item abcdef123456"
    messages[31].content = "Actually, use the western gate instead."
    messages[35].content = "Going forward, respond in Spanish."
    selected = select_history(messages, positions)
    assert len(selected) < len(messages)
    for n in (15, 18, 20, 31, 35):
        assert messages[n] in selected
        assert messages[n].text not in selected[0].text


def test_original_indexes_recover_omitted_evidence_then_expire():
    context = conversation()
    original = context.conversation.messages
    number = next(i for i, m in enumerate(original, 1) if "history exhibit" in m.text)
    engine = MagicMock(engine_id="mock", supports_native_tools=True)
    engine.generate.side_effect = [
        {
            "content": "",
            "tool_calls": [
                {
                    "name": "conversation_history",
                    "id": "lookup",
                    "arguments": {"message_index": number},
                }
            ],
        },
        {"content": REFERENCE},
    ]
    agent = NativeOpenHandsAgent(engine, "mock")
    result = agent.run(QUESTION, context)
    assert engine.generate.call_count == 2
    assert "history exhibit" in result.tool_results[0].content
    assert "conversation_history" not in agent._executor._tools
    assert not agent._history_positions
    engine.generate.side_effect = None
    engine.generate.return_value = {"content": "New conversation"}
    agent.run("Hello")
    assert not agent._executor._session_read_only
    assert "mint compass" not in str(engine.generate.call_args)


def test_model_cannot_write_with_a_reduced_view(tmp_path):
    path = str(tmp_path / "items.db")
    with ItemStore(path) as store:
        item = store.add_item("Keep this task", "task")
    engine = MagicMock(engine_id="mock", supports_native_tools=True)
    engine.generate.side_effect = [
        {
            "content": "",
            "tool_calls": [
                {
                    "name": "item_store",
                    "id": "action",
                    "arguments": {"action": "delete", "id": item.id},
                }
            ],
        },
        {"content": "Stopped"},
    ]
    agent = NativeOpenHandsAgent(engine, "mock", tools=[ItemStoreTool(path)])
    result = agent.run(QUESTION, conversation())
    assert not result.tool_results[0].success
    assert result.tool_results[0].metadata["context_read_only"]
    with ItemStore(path) as store:
        assert store.get_item(item.id)


def test_grading_requires_exact_facts_and_format():
    assert all(grade(REFERENCE).values())
    for wrong in (
        "Maple Hall | mint compass | 14:35",
        "Cedar Annex | 14:35",
        "Cedar Annex, mint compass, 14:35",
        REFERENCE + " more",
    ):
        assert not all(grade(wrong).values())


@pytest.mark.parametrize("stream", [False, True])
def test_long_chat_retains_evidence_through_chat_api(tmp_path, monkeypatch, stream):
    from tests.release import long_chat, runner

    runner.isolated_profile(tmp_path, monkeypatch)
    stats = long_chat.run(tmp_path, "offline", stream)
    assert stats["calls"] == 1 and stats["requests"] == 0
    assert not stats["blocked"]
    assert stats["evidence_in_prompt"] and stats["current_intact"]
    assert stats["sent_messages"] <= stats["prior_messages"] // 2
    assert all(stats["quality"].values())
