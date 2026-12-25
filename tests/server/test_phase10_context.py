"""Multi-turn API conversations using only synthetic Today records."""

import json
from datetime import date, datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from friday.agents.specialists.availability import Limit
from friday.agents.specialists.followups import prepare
from friday.agents.specialists.interpretation import resolve
from friday.core.types import Message, Role
from friday.tools.item_store import ItemStore
from tests.server.test_phase6_reports import ask
from tests.server.test_phase6_stores import friday
from tests.server.test_phase9_planning import history, reply


@pytest.fixture
def chat(tmp_path):
    path = tmp_path / "items.db"
    app, engine = friday(path)
    app.state.config.server.planning_interpreter = True
    with ItemStore(str(path)) as db, TestClient(app) as client:
        db.add_item("Lab", "task", due_date=date.today().isoformat())
        db.add_item("Slides", "task")
        db.add_item("Reading", "task")
        messages = []

        def send(text, stream=False):
            result = ask(
                client, text, stream, request_id=f"m{len(messages)}", history=messages
            )
            content = (
                result.text
                if stream
                else result.json()["choices"][0]["message"]["content"]
            )
            messages.extend(
                [
                    {"role": "user", "content": text},
                    {"role": "assistant", "content": content},
                ]
            )
            return content

        yield send, engine, db, messages


@pytest.mark.parametrize("stream", [False, True])
def test_corrections_override_prior_caps_in_both_modes(chat, stream):
    send, engine, db, _ = chat
    assert "up to 1 session" in send("Plan my day, only one session today.")
    assert "up to 2 sessions" in send("Actually, make it two.", stream)
    assert "up to 2 sessions" in send("Plan my day")
    assert all(t.status == "open" for t in db.list_items())
    engine.generate.assert_not_called()


def test_time_answer_is_never_converted_to_a_count(chat):
    send, engine, _, _ = chat
    send("Plan my day")
    question = send("Actually, I only have 30 minutes.")
    assert question.count("?") == 1 and "30 minutes" in question
    assert "Suggested plan" not in question
    answer = send("One")
    assert "up to 1 session" in answer and "30 minutes" in answer
    assert "up to 1 session" in send("Plan my day")
    engine.generate.assert_not_called()


@pytest.mark.parametrize(
    "request_text",
    ["What about tomorrow?", "Actually, keep today free. What about tomorrow?"],
)
def test_tomorrow_preserves_earlier_deadlines(chat, request_text):
    send, engine, db, messages = chat
    messages.extend(history("No work today."))
    messages.extend(history("I can do one session tomorrow."))
    assert "No work sessions" in send("Plan my day")
    answer = send(request_text)
    tomorrow = date.today() + timedelta(days=1)
    assert f"**{tomorrow} to {tomorrow}**" in answer
    plan = answer.split("**Suggested plan**")[1]
    assert "Lab" not in plan and "due earlier" in plan
    assert plan.count(f"- {tomorrow} ·") == 1
    assert next(t for t in db.list_items() if t.title == "Lab").due_date == str(
        date.today()
    )
    engine.generate.assert_not_called()


@pytest.mark.parametrize("via_pick", [True, False])
def test_move_only_selected_session_leaves_today_untouched(chat, via_pick):
    send, engine, db, _ = chat
    before = [t.to_dict() for t in db.list_items()]
    first = send("Plan my day")
    selected = first.split("**Suggested plan**")[1].splitlines()[2].split("[")[1][:12]
    if via_pick:
        assert selected in send("the second one")
        result = send("Move that to tomorrow")
    else:
        result = send("Move the second one to tomorrow")
    plan = result.split("**Suggested plan**")[1]
    assert plan.count(f"- {date.today() + timedelta(days=1)} ·") == 1
    assert selected in plan
    assert [t.to_dict() for t in db.list_items()] == before
    engine.generate.assert_not_called()


def test_move_whole_plan_and_change_capacity(chat):
    send, engine, _, _ = chat
    send("Plan my day")
    tomorrow = date.today() + timedelta(days=1)
    shifted = send("Move that to tomorrow")
    assert shifted.count(f"- {tomorrow} ·") == 2
    assert "due earlier" in shifted
    corrected = send("Actually, just one")
    assert corrected.count(f"- {tomorrow} ·") == 1
    engine.generate.assert_not_called()


def test_pending_status_change_needs_user_selection_and_verification(chat):
    send, engine, db, _ = chat
    listed = send("List my tasks")
    ids = [
        line.rsplit("[", 1)[1][:12]
        for line in listed.splitlines()
        if line.lstrip().startswith("- ")
    ]
    assert "Which item" in send("Mark it done")
    assert all(t.status == "open" for t in db.list_items())
    response = send("The second one")
    assert ids[1] in response and "done" in response.lower()
    assert {t.id for t in db.list_items() if t.status == "done"} == {ids[1]}
    engine.generate.assert_not_called()


def test_ordinal_alone_reloads_current_data_and_never_applies_delete(chat):
    send, engine, db, messages = chat
    task = db.list_items()[0]
    messages.extend(
        [
            {"role": "user", "content": "List my tasks"},
            {"role": "assistant", "content": f"1. Stale name [{task.id}]"},
        ]
    )
    selected = send("the first one")
    assert task.title in selected and "Stale name" not in selected
    send("Plan my day")
    assert "Which item" in send("Delete it")
    assert "?" in send("the first one")
    assert len(db.list_items()) == 3
    engine.generate.assert_not_called()


def test_brief_and_portfolio_can_be_refined(chat):
    send, engine, db, _ = chat
    db.add_item("Internship", "project", status="done", needs_update=True)
    db.add_item("Award", "achievement", status="done", needs_update=True)
    assert "Morning brief" in send("Show my morning brief")
    brief = send("What about tomorrow?")
    assert "Morning brief" in brief
    assert (date.today() + timedelta(days=1)).strftime("%b %d, %Y") in brief
    assert "Award" in send("Review my portfolio")
    projects = send("Just the projects")
    assert "Internship" in projects and "Award" not in projects
    engine.generate.assert_not_called()


def test_unfamiliar_followup_shares_only_latest_text_and_plan_scope(chat):
    send, engine, _, _ = chat
    send("Plan my day in three sessions")
    text = "Actually, I can squeeze in a single block after lunch."
    engine.generate.return_value = reply(text, 1, evidence_turn=2)
    result = send(text)
    assert "up to 1 session" in result and "Suggested window — after lunch." in result
    engine.generate.assert_called_once()
    args, kwargs = engine.generate.call_args
    assert not kwargs.get("tools")
    assert json.loads(args[0][-1].text) == {
        "turns": {"2": text},
        "request_turn": 2,
        "active_plan": "today",
    }


@pytest.mark.parametrize(
    "text,window",
    [
        (
            "Correction: I have only space for a single focus slot before school.",
            "before school",
        ),
        (
            "There’s only time for 1 study session after my internship!",
            "after my internship",
        ),
        ("I only have room for one work block before dinner.", "before dinner"),
    ],
)
def test_explicit_window_is_local_and_survives_a_repeat(chat, text, window):
    send, engine, db, _ = chat
    before = [item.to_dict() for item in db.list_items()]
    send("Plan my day after work")
    for result in (send(text), send("Show it again")):
        assert "up to 1 session" in result and "after work" not in result
        assert f"Suggested window — {window}." in result
        assert result.count(f"- {date.today()} ·") == 1
    assert [item.to_dict() for item in db.list_items()] == before
    engine.generate.assert_not_called()


@pytest.mark.parametrize(
    "text",
    [
        "There is only room for one block after class?",
        "Actually, there's only room for one block after class or before lunch.",
        "There's only room for one block after work unless a meeting runs late.",
        "I only have time for one session before school tomorrow.",
        "There's only room for one session after work. Email my manager.",
        "I only have time for one session before 10 am.",
        "If there's only room for one block after my shift.",
        "Sam said there’s only time for one slot before work.",
        "There is only space for 1 blocks after lunch.",
        "There is only time for one hour after dinner.",
    ],
)
def test_ambiguous_or_mixed_window_is_not_a_local_limit(text):
    past = [
        Message(Role.USER, "Plan my day"),
        Message(Role.ASSISTANT, "Suggested plan"),
    ]
    turn = prepare(text, past, datetime.now().astimezone())
    assert turn.inline is None
    goal, _ = resolve(turn)
    assert goal is None or goal.clarification


@pytest.mark.parametrize("initial", ["Plan my week", "Plan tomorrow", "Tell me a joke"])
def test_window_needs_active_today_plan(initial):
    past = [Message(Role.USER, initial), Message(Role.ASSISTANT, "Understood.")]
    turn = prepare(
        "There is only room for one block after class.", past, datetime.now()
    )
    assert turn.inline is None
    goal, _ = resolve(turn)
    assert goal is None or goal.clarification


@pytest.mark.parametrize("stream", [False, True])
@pytest.mark.parametrize("period", ["today", "tomorrow"])
def test_revision_keeps_user_window_and_active_day(chat, period, stream):
    send, engine, db, _ = chat
    before = [item.to_dict() for item in db.list_items()]
    send("Plan tomorrow" if period == "tomorrow" else "Plan my day after work")
    text = "Actually, there's only room for two blocks before class."
    engine.generate.return_value = reply(text, 2, evidence_turn=2, day=period)
    result = send(text, stream)
    assert "Suggested window — before class." in result
    assert "after work" not in result and "up to 2 sessions" in result
    day = date.today() + timedelta(days=period == "tomorrow")
    assert result.count(f"- {day} ·") == 2
    assert [item.to_dict() for item in db.list_items()] == before
    engine.generate.assert_called_once()


@pytest.mark.parametrize(
    "text",
    [
        "Actually, one block before class or after lunch.",
        "Actually, one block after class unless I have a meeting.",
        "Actually, I can't manage one block after work.",
        "Actually, one block after an unspecified event.",
    ],
)
def test_unresolved_timing_is_not_silently_discarded(chat, text):
    send, engine, _, _ = chat
    send("Plan my day")
    engine.generate.return_value = reply(text, 1, evidence_turn=2)
    result = send(text)
    assert "?" in result and "Suggested plan" not in result
    engine.generate.assert_called_once()


def test_possible_action_does_not_enter_the_read_only_interpreter(chat):
    send, engine, _, _ = chat
    send("Plan my day")
    # The action guard reserves "change" for ordinary chat, even in a condition.
    engine.generate.return_value = {"content": "Which time should I use?"}
    result = send("Actually, one block after class unless plans change.")
    assert "Suggested plan" not in result
    engine.generate.assert_called_once()
    assert "response_format" not in engine.generate.call_args.kwargs


def test_an_invented_window_in_model_evidence_is_rejected(chat):
    send, engine, _, _ = chat
    send("Plan my day")
    text = "Actually, only one block after class."
    engine.generate.return_value = reply(
        text.replace("class", "work"), 1, evidence_turn=2
    )
    result = send(text)
    assert (
        "?" in result and "after work" not in result and "Suggested plan" not in result
    )


def test_short_answer_keeps_tomorrow_as_the_target(chat):
    send, engine, _, _ = chat
    send("Plan tomorrow")
    assert "30 minutes tomorrow" in send("30 minutes")
    tomorrow = date.today() + timedelta(days=1)
    plan = send("Make that a 2-session plan")
    assert "30 minutes tomorrow" in plan
    assert plan.count(f"- {tomorrow} ·") == 2
    engine.generate.assert_not_called()


def test_clarification_does_not_leak_into_new_topic(chat):
    send, engine, _, messages = chat
    send("Plan my day")
    assert "How many" in send("30 minutes")
    assert "up to 3 sessions" in send("New topic. Plan my day")
    messages.extend(history("Tell me a joke"))
    assert "Suggested plan" not in send("What about tomorrow?")
    engine.generate.assert_not_called()


@pytest.mark.parametrize(
    "constraint,expected",
    [
        ("No work today.", 3),
        ("Today is my day off.", 3),
        ("No work tomorrow.", 0),
        ("I can do two sessions tomorrow.", 2),
    ],
)
def test_yesterdays_relative_date_is_bound_in_chat_timezone(constraint, expected):
    now = datetime(2027, 1, 2, 0, 5, tzinfo=timezone(timedelta(hours=5, minutes=30)))
    previous = now - timedelta(minutes=10)
    history_turns = [
        Message(
            Role.USER,
            constraint,
            metadata={"timestamp_ms": int(previous.timestamp() * 1000)},
        )
    ]
    turn = prepare("Plan my day", history_turns, now)
    goal, _ = resolve(turn)
    assert goal.day == now.date() and goal.sessions == expected


def test_timestamp_roundtrip_via_api_and_explicit_reset(chat):
    send, engine, _, messages = chat
    yesterday = int(
        (datetime.now().astimezone() - timedelta(days=1)).timestamp() * 1000
    )
    messages.extend(
        [dict(m, timestamp_ms=yesterday) for m in history("No work today.")]
    )
    assert "up to 3 sessions" in send("Plan my day")
    assert "No work sessions" in send("No work today.")
    assert "up to 3 sessions" in send("Start over. Plan my day")
    engine.generate.assert_not_called()


def test_user_corrections_beat_saved_preferences_until_reset():
    now = datetime.now().astimezone()
    turns = [
        Message(Role.USER, "Plan my day, only one session today."),
        Message(Role.ASSISTANT, "Suggested plan"),
        Message(Role.USER, "Actually, make it two."),
        Message(Role.ASSISTANT, "Suggested plan"),
    ]
    saved = (Limit("day", 0),)
    goal, _ = resolve(prepare("Plan my day", turns, now), saved=saved)
    assert goal.sessions == 2
    reset, _ = resolve(prepare("Start over. Plan my day", turns, now), saved=saved)
    assert reset.sessions == 0


def test_duration_correction_reopens_an_earlier_count(chat):
    send, engine, _, _ = chat
    send("Plan my day, only one session today.")
    assert "How many" in send("Actually, I only have 30 minutes.")
    assert "up to 2 sessions" in send("Two")
    engine.generate.assert_not_called()


@pytest.mark.parametrize("text", ["the second one", "New topic. The first one"])
def test_missing_or_reset_candidates_cannot_trigger_an_update(chat, text):
    send, engine, db, messages = chat
    task = db.list_items()[0]
    messages.extend(
        [
            {"role": "user", "content": "List my tasks"},
            {"role": "assistant", "content": f"1. One [{task.id}]\n2. Two [{task.id}]"},
        ]
    )
    assert "Which item" in send(text)
    assert all(item.status == "open" for item in db.list_items())
    engine.generate.assert_not_called()


def test_expired_list_is_not_a_task_edit_target(chat):
    send, engine, db, messages = chat
    send("List my tasks")
    yesterday = int(
        (datetime.now().astimezone() - timedelta(days=1)).timestamp() * 1000
    )
    for message in messages:
        message["timestamp_ms"] = yesterday
    assert "Which item" in send("Mark the second one done")
    assert all(item.status == "open" for item in db.list_items())
    engine.generate.assert_not_called()


def test_invalid_revision_cannot_reuse_an_old_count_or_add_tools(chat):
    send, engine, db, _ = chat
    send("Plan my day in three sessions")
    text = "Actually I can squeeze in one block."
    engine.generate.return_value = reply(text, 1, evidence_turn=1)
    assert "How many work sessions" in send(text)
    assert "up to 1 session" in send("One")
    assert all(item.status == "open" for item in db.list_items())
    engine.generate.assert_called_once()


def test_tomorrows_unresolved_constraint_needs_tomorrow_evidence(chat):
    send, engine, _, messages = chat
    text = "I can squeeze in only one block tomorrow."
    messages.extend(history(text))
    assert "up to 3 sessions" in send("Plan my day")
    engine.generate.return_value = reply(text, 1, day="tomorrow")
    result = send("What about tomorrow?")
    assert "up to 1 session" in result
    assert result.count(f"- {date.today() + timedelta(days=1)} ·") == 1
    engine.generate.assert_called_once()


def test_explicit_reuse_needed_before_reading_prior_links(chat):
    send, engine, _, messages = chat
    messages.extend(history("Plan my day using links: https://example.org"))
    assert "same links" in send("Actually, just two")
    engine.generate.assert_not_called()
