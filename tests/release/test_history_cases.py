"""Offline checks for context carried between interleaved topics."""

from unittest.mock import MagicMock

import pytest

from friday.agents._stubs import AgentContext
from friday.agents.history_selection import reconcile_meeting_place
from friday.agents.native_openhands import NativeOpenHandsAgent
from friday.core.types import Message, Role

from . import long_chat, runner
from .history_cases import CASES, grade_handoff, grade_station

# Captured replies to the synthetic station case after history selection.
NIM_REPLY = "Meet under the blue clock at the station at 08:20. Tom has the tickets."
GROQ_REPLY = (
    "**Brighton train meetup**\n\n"
    "- **Where:** Beside the station coffee kiosk (the spot under the blue clock, "
    "fenced off).  \n- **When:** **08:20**\u202fam (so you can grab breakfast before "
    "the train).  \n- **Who has the tickets:** **Tom** is bringing the tickets."
)


@pytest.mark.parametrize("stream", [False, True])
def test_medium_history_with_a_long_reply(tmp_path, monkeypatch, stream):
    runner.isolated_profile(tmp_path, monkeypatch)
    messages = long_chat.compact_transcript()
    monkeypatch.setattr(long_chat, "transcript", lambda: messages)
    result = long_chat.run(tmp_path, "offline", stream)
    assert result["sent_messages"] < len(messages) + 1
    assert result["current_intact"] and result["evidence_in_prompt"]
    assert all(result["quality"].values()) and result["requests"] == 0


@pytest.mark.parametrize("case", CASES)
@pytest.mark.parametrize("stream", [False, True])
def test_interleaved_history(tmp_path, monkeypatch, case, stream):
    runner.isolated_profile(tmp_path, monkeypatch)
    assert sum(len(m["content"]) for m in CASES[case].messages()) > 6000
    stats = long_chat.run(tmp_path, "offline", stream, case)
    assert stats["calls"] == 1 and stats["requests"] == 0
    assert not stats["blocked"] and "error" not in stats
    assert stats["current_intact"] and "quality" not in stats
    full = stats["prior_messages"] + 2
    if case in ("handoff", "station"):
        assert stats["sent_messages"] < full
    elif case in ("pronoun", "reset"):
        assert stats["sent_messages"] == full
    assert stats["evidence_in_prompt"], stats["missing_messages"]


def test_search_from_visible_landmark_recovers_the_latest_location():
    scenario = CASES["station"]
    context = AgentContext()
    for row in scenario.messages()[:-1]:
        context.conversation.add(Message(Role(row["role"]), row["content"]))
    engine = MagicMock(engine_id="mock", supports_native_tools=True)
    prompts = []

    def generate(prompt, **kwargs):
        prompts.append(list(prompt))
        if len(prompts) == 1:
            assert any("coffee kiosk" in m.text for m in prompt)
            return {
                "content": "",
                "tool_calls": [
                    {
                        "name": "conversation_history",
                        "id": "station-search",
                        "arguments": {"message_index": 0, "query": "kiosk"},
                    }
                ],
            }
        return {"content": "Offline replay."}

    engine.generate.side_effect = generate
    agent = NativeOpenHandsAgent(engine, "mock")
    result = agent.run(scenario.question, context)
    assert len(prompts) == 2 and result.tool_results[0].success
    fetched = prompts[-1][-1]
    assert fetched.role == Role.TOOL
    assert fetched.text.index("Under the blue clock") < fetched.text.index(
        "coffee kiosk"
    )


def test_station_grader_rejects_old_and_cross_trip_details():
    answer = "Meet under the blue clock at 08:20. Tom has the tickets."
    assert all(grade_station(answer).values())
    for wrong in (
        answer.replace("blue clock", "coffee kiosk"),
        answer.replace("08:20", "08:40"),
        answer.replace("Tom", "Nina"),
        answer + " Or Sunday at the museum.",
        GROQ_REPLY,
    ):
        assert not all(grade_station(wrong).values())


@pytest.mark.parametrize("stream", [False, True])
@pytest.mark.parametrize("reply", [NIM_REPLY, GROQ_REPLY], ids=["nim", "groq"])
def test_station_replay_preserves_other_fields(tmp_path, monkeypatch, reply, stream):
    runner.isolated_profile(tmp_path, monkeypatch)
    stats = long_chat.run(tmp_path, "offline", stream, "station", replay=reply)
    assert stats["calls"] == 1 and stats["requests"] == 0
    assert not stats["blocked"] and stats["evidence_in_prompt"]
    assert all(stats["quality"].values()), stats
    expected = reply.replace(
        "Beside the station coffee kiosk (the spot under the blue clock, fenced off)",
        "Under the blue clock",
    )
    assert stats["replayed_answer"] == expected


def test_meeting_repair_requires_unambiguous_user_evidence():
    question = "Where will we meet for the rehearsal?"
    plan = Message(Role.USER, "For the rehearsal we agreed to meet at the lobby.")
    update = Message(Role.USER, "The lobby is closed. By the fountain it is.")
    answer = "Location: At the lobby (by the fountain)."
    assert reconcile_meeting_place(question, [plan, update], answer) == (
        "Location: By the fountain."
    )
    direct = Message(Role.USER, "The lobby is closed. Let's meet by the fountain.")
    assert reconcile_meeting_place(question, [plan, direct], answer) == (
        "Location: by the fountain."
    )
    for history in (
        [update],
        [plan, Message(Role.ASSISTANT, update.text)],
        [plan, update, Message(Role.USER, "The lobby is open again.")],
        [plan, update, Message(Role.USER, "The rehearsal moved to the depot.")],
        [
            plan,
            update,
            Message(Role.USER, "The fountain is blocked. By the tree it is."),
        ],
    ):
        assert reconcile_meeting_place(question, history, answer) == answer
    for unchanged in (
        "Location: By the fountain (the lobby is closed).",
        "Location: At the lobby (not by the fountain).",
        "Location: At the lobby (by the fountain at 09:00).",
        "We planned to meet at the lobby (by the fountain).",
        answer + "\nWhere: By the fountain.",
    ):
        assert reconcile_meeting_place(question, [plan, update], unchanged) == unchanged


def test_handoff_grader_rejects_conflicting_project_and_superseded_details():
    row = "Harbor | Noor | Thursday 15:30 UTC | #harbor-ops | signed QA report"
    assert all(grade_handoff(row).values())
    for before, after, check in (
        ("Harbor", "Atlas", "project"),
        ("Noor", "Leo", "corrected_owner"),
        ("Thursday 15:30", "Friday 11:00", "corrected_slot"),
        ("#harbor-ops", "#atlas-ops", "accepted_channel"),
        ("signed QA report", "verbal okay", "release_gate"),
        ("Harbor", "Harbor OPS-481", "no_stale_or_internal_details"),
        ("Harbor | Noor", "Noor | Harbor", "exact_row"),
    ):
        grade = grade_handoff(row.replace(before, after))
        assert not grade[check] and not grade["exact_row"]
