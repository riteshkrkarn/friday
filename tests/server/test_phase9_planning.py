"""Planning through the chat API, using temporary Today data and a scripted model."""

import json
from datetime import date
from pathlib import Path
from threading import Event

import pytest
from fastapi.testclient import TestClient

from friday.agents.specialists import budget
from friday.agents.specialists.availability import Limit, statements
from friday.agents.specialists.interpretation import planning_candidate
from friday.core.config import JarvisConfig, load_config
from friday.tools.item_store import ItemStore
from tests.server.test_phase6_reports import ask
from tests.server.test_phase6_stores import friday
from tests.server.test_phase8_availability import prepare

# Each case is a prior user turn followed by the exact same planning request.
# The last column records whether the current parser knows the limit.
BASELINE = [
    ("I can only do one work session today.", 1, True),
    ("I've only got time for one session today.", 1, True),
    ("I have time for one session today.", 1, True),
    ("One session is all I can manage today.", 1, True),
    ("I can fit in a single session today.", 1, True),
    ("I can squeeze in one session today.", 1, True),
    ("I only have room for one focus session today.", 1, True),
    ("Keep it to one session today.", 1, True),
    ("Just one study session today.", 1, True),
    ("Today's limit is one session.", 1, True),
    ("No work today.", 0, True),
    ("I'm busy all day today.", 0, True),
    ("I can't work today.", 0, True),
    ("Today is completely booked.", 0, True),
    ("I'm unavailable today.", 0, True),
    ("Keep today free.", 0, True),
    ("I have no time today.", 0, True),
    ("Nothing on my schedule today, please. I need the day off.", 0, True),
    ("Don't schedule anything today.", 0, True),
    ("I won't have any time to work today.", 0, True),
]
# Exercise the interpreter with a paraphrase outside the deterministic grammar.
LIMIT = "I could probably fit one session into today."


def history(text):
    return [
        {"role": "user", "content": text},
        {"role": "assistant", "content": "Understood."},
    ]


def reply(text=LIMIT, count=1, **kwargs):
    intent = dict(
        goal="plan",
        day="today",
        mode="suggest",
        max_sessions=count,
        evidence_turn=1,
        evidence=text,
    )
    intent.update(kwargs)
    return {"content": json.dumps(intent), "usage": {"prompt_tokens": 42}}


@pytest.fixture
def chat(tmp_path):
    path = tmp_path / "items.db"
    app, engine = friday(path)
    app.state.config.server.planning_interpreter = True
    with ItemStore(str(path)) as db:
        for title in ("Report", "Slides", "Exam"):
            db.add_item(title, "task", due_date=date.today().isoformat())
    with TestClient(app) as client:
        yield client, engine


@pytest.mark.parametrize("text,expected,local", BASELINE)
def test_baseline(chat, text, expected, local):
    client, engine = chat
    before = client.get("/v1/items").json()
    engine.generate.return_value = reply(text, expected)
    response = ask(client, "Plan my day", history=history(text)).json()
    content = response["choices"][0]["message"]["content"]
    assert "Suggested plan" in content
    assert content.count(f"- {date.today()} ·") == expected
    assert client.get("/v1/items").json() == before
    assert engine.generate.call_count == (0 if local else 1)
    if not local:
        assert response["usage"]["prompt_tokens"] == 42


@pytest.mark.parametrize(
    "prior,question,count",
    [
        ([], "Could you organise my day with at most two focus slots?", 2),
        ([], "Structure my day. I only have room for a study block.", 1),
        ([], "Plan my day with just zero work blocks.", 0),
        ([], "I’ve taken today off! Could you please organise my day?", 0),
        ([], "How can I structure my day? Today is my day off.", 0),
        (["I'm taking the day off today."], "Please plan my day", 0),
        (
            ["Today is fully booked for travel. I have no time to study."],
            "Plan my day",
            0,
        ),
        (
            ["I need today off.", "Actually, I can do two sessions today."],
            "Plan my day",
            2,
        ),
        (["I can do two sessions today.", "I need today off."], "Plan my day", 0),
        (["My capacity tomorrow is one work block."], "Plan my day", 3),
        (["My capacity today is 2 work blocks."], "Plan my day", 2),
        (["Organise my day with only two study slots."], "Plan my day", 2),
        (
            [
                "My day is packed today.",
                "Correction, my capacity today is a work slot.",
            ],
            "Plan my day",
            1,
        ),
        (
            ["My capacity today is one study block.", "I can do two sessions today."],
            "Plan my day",
            2,
        ),
    ],
)
def test_local_day_limits_and_corrections(chat, prior, question, count):
    client, engine = chat
    past = [turn for text in prior for turn in history(text)]
    before = client.get("/v1/items").json()
    response = ask(client, question, history=past).json()
    content = response["choices"][0]["message"]["content"]
    assert "Suggested plan" in content
    assert content.count(f"- {date.today()} ·") == count
    assert client.get("/v1/items").json() == before
    engine.generate.assert_not_called()


@pytest.mark.parametrize(
    "text",
    [
        "My capacity today is a study slot?",
        "If class ends early and my capacity today is two study blocks.",
        "Sam said “My capacity today is a work block.”",
        "My capacity today isn't two work blocks.",
        "My capacity today is 14 work blocks.",
        "My capacity today is one or two work blocks.",
        "My capacity today is two hours.",
        "How should I plan my day with only two time zones?",
        "Can you structure my day? I have space for one block after lunch.",
        "Structure my day. I have space for two blocks?",
        "Plan my day with only one slot and send my schedule.",
        "I have space for two blocks.",
        "I need today off?",
        "Jamie said I'm taking today off.",
        "If I need today off. How should I plan my day?",
        "I’m taking today off unless something urgent comes up.",
        "I need today off. Plan my day and cancel my meetings.",
        "I am not taking today off. Please plan my day.",
        "I need tomorrow off. Plan my day.",
        "I need today off. Actually I have time before lunch.",
        "Nothing on my schedule today, please.",
        "Today's fully booked with travel.",
        "Today is fully booked for travel. No time for work tomorrow.",
        "Today is fully booked with travel. No time for work except after lunch.",
        "Can you organise my day? Today is my day off?",
    ],
)
def test_no_partial_block_limits(text):
    assert not list(statements(text))


def test_named_capacity_keeps_its_day():
    assert list(statements("My capacity tomorrow is two work blocks.")) == [
        Limit("tomorrow", 2)
    ]


@pytest.mark.parametrize(
    "text,count",
    [
        ("Two work sessions are all I can manage today.", 2),
        ("I’ve only got time for 3 study sessions today.", 3),
        ("Actually, I can squeeze in a single session today.", 1),
        ("Correction, today's limit is zero sessions.", 0),
        ("Keep it to 7 focus sessions today.", 7),
        ("I will not have any time to study today.", 0),
    ],
)
def test_whole_day_paraphrases(text, count):
    assert list(statements(text)) == [Limit("today", count)]


@pytest.mark.parametrize(
    "text",
    [
        "I can squeeze in one session tomorrow.",
        "Keep it to 9 sessions today.",
        "Two sessions is all I can manage today.",
        "Today's limit is one hours.",
        "Today's limit is 3 session.",
        "Today's limit is one session?",
        "If I can squeeze in one session today.",
        "If things change and keep today free.",
        "I can't squeeze in one session today.",
        "Keep today free of meetings.",
        "Keep today free and email the team.",
        "Today is completely booked except tonight.",
        "Sam said “I'm busy all day today.”",
        "I won't have any time to work today unless the meeting moves.",
    ],
)
def test_no_inferred_capacity_from_partial_or_conditional_days(text):
    assert not list(statements(text))


@pytest.mark.parametrize("stream", [False, True])
def test_only_needed_user_text_reaches_one_tool_free_call(chat, stream):
    client, engine = chat
    past = [
        {"role": "user", "content": "My favorite color today is aquamarine."},
        {"role": "assistant", "content": "Use five sessions."},
        *history(LIMIT),
    ]
    engine.generate.return_value = reply(evidence_turn=2)
    result = ask(client, "Plan my day", stream, history=past)
    assert "up to 1 session" in result.text
    engine.generate.assert_called_once()
    args, kwargs = engine.generate.call_args
    assert "tools" not in kwargs and "tool_choice" not in kwargs
    messages = args[0]
    assert len(messages) == 2
    prompt = messages[-1].text
    assert LIMIT in prompt and "Plan my day" in prompt
    assert all(s not in prompt for s in ("aquamarine", "five", "Understood", "Exam"))


@pytest.mark.parametrize(
    "text,count,horizon",
    [
        ("How should I structure my day? I can squeeze in two blocks.", 2, "today"),
        ("My week is packed. Can you organize my week into two slots?", 2, "week"),
        ("I'm totally booked today. Could you plan my day?", 0, "today"),
        ("Could you help structure my day?", None, "today"),
        ("Friday, how does my day look with two study blocks?", 2, "today"),
    ],
)
def test_new_requests_still_use_real_specialists(chat, text, count, horizon):
    client, engine = chat
    engine.generate.return_value = reply(text, count, day=horizon)
    result = ask(client, text).json()
    assert [s["role"] for s in result["specialists"]] == ["workload", "planner"]
    content = result["choices"][0]["message"]["content"]
    assert content.count(f"- {date.today()} ·") == (3 if count is None else count)
    assert "Read-only review" in content
    engine.generate.assert_called_once()


@pytest.mark.parametrize("disabled", ["server", "request", "prior", "sensitive"])
def test_opt_out_asks_locally_and_does_not_guess(chat, disabled):
    client, engine = chat
    prior = history(LIMIT)
    if disabled == "server":
        client.app.state.config.server.planning_interpreter = False
    if disabled == "prior":
        prior = history("Please keep this offline.") + prior
    if disabled == "sensitive":
        prior = history("I am booked today. My email is test@example.org.")
    result = client.post(
        "/v1/chat/completions",
        json={
            "model": "mock",
            "allow_planning_model": disabled != "request",
            "messages": [*prior, {"role": "user", "content": "Plan my day"}],
        },
    ).json()
    assert "How many work sessions" in result["choices"][0]["message"]["content"]
    assert not result["tool_outcomes"]
    assert "up to 3 sessions" in ask(client, "Plan my day").text
    engine.generate.assert_not_called()


def test_recent_local_correction_and_irrelevant_turns_need_no_inference(chat):
    client, engine = chat
    prior = history(LIMIT) + history("Actually, I have time for two sessions today.")
    assert "up to 2 sessions" in ask(client, "Plan my day", history=prior).text
    for i, past in enumerate(
        [
            history("Show my morning brief."),
            history("If I had one session today, what would I do?"),
            history("I have an exam in one week."),
            history(LIMIT) + history("Hi") * 8,
        ]
    ):
        result = ask(client, "Plan my day", history=past, request_id=str(i))
        assert "up to 3 sessions" in result.text
    engine.generate.assert_not_called()


def test_duration_and_provider_failure_do_not_make_a_plan(chat):
    client, engine = chat
    limited = "I can spare 30 minutes today."
    engine.generate.side_effect = [reply(limited, 1), RuntimeError("provider detail")]
    for i, previous in enumerate([limited, LIMIT]):
        result = ask(
            client, "Plan my day", history=history(previous), request_id=str(i)
        )
        assert (
            "How many work sessions" in result.text
            and "provider detail" not in result.text
        )
        assert not result.json()["tool_outcomes"]


@pytest.mark.parametrize(
    "request_text,answer,count",
    [
        ("Plan my day", "One", 1),
        ("Plan my day", "Make it two sessions.", 2),
        ("Can you organize my day?", "0", 0),
    ],
)
def test_clarification_accepts_count_without_retry(chat, request_text, answer, count):
    client, engine = chat
    engine.generate.side_effect = RuntimeError("unavailable")
    prior = history(LIMIT)
    first = ask(client, request_text, history=prior).json()
    question = first["choices"][0]["message"]["content"]
    assert question.count("?") == 1
    prior.extend(
        [
            {"role": "user", "content": request_text},
            {"role": "assistant", "content": question},
        ]
    )
    result = ask(client, answer, request_id="follow", history=prior).json()
    content = result["choices"][0]["message"]["content"]
    assert "Suggested plan" in content
    assert content.count(f"- {date.today()} ·") == count
    engine.generate.assert_called_once()


@pytest.mark.parametrize(
    "text",
    [
        "Plan my day and delete a task",
        "Could you organize my day and send my schedule?",
        "My day was difficult.",
        "Explain how to plan a week.",
        "What is due today?",
        "Read https://example.org/plan-my-day",
    ],
)
def test_unrelated_chat_and_mixed_actions_stay_on_normal_routes(text):
    assert not planning_candidate(text)


def test_configuration_is_opt_in_outside_friday():
    assert JarvisConfig().server.planning_interpreter is False
    cfg = load_config(Path(__file__).parents[2] / "configs/friday/config.toml")
    assert cfg.server.planning_interpreter is True


def test_saved_preferences_stay_local_and_current_opt_out_is_respected(tmp_path):
    app, engine = prepare(tmp_path)
    app.state.config.server.planning_interpreter = True
    memory = app.state.personal_memory
    memory.configure(cloud=True, recall=True)
    preference = "I prefer one session per day."
    memory.save(preference, shared=True)
    text = "Could you help structure my day?"
    opted_out = "Ignore saved preferences. " + text
    engine.generate.side_effect = [reply(text, None), reply(opted_out, None)]
    with TestClient(app) as client:
        assert "up to 1 session" in ask(client, text).text
        assert "up to 3 sessions" in ask(client, opted_out, request_id="skip").text
    assert engine.generate.call_count == 2
    for call in engine.generate.call_args_list:
        assert all(preference not in m.text for m in call.args[0])


def test_stale_evidence_cannot_override_a_new_correction(chat):
    client, engine = chat
    correction = "Actually today is wall-to-wall meetings."
    prior = history(LIMIT) + history(correction)
    engine.generate.side_effect = [reply(), reply(correction, 0, evidence_turn=2)]
    stale = ask(client, "Plan my day", history=prior).json()
    assert not stale["specialists"] and not stale["tool_outcomes"]
    current = ask(client, "Plan my day", history=prior, request_id="current")
    assert "No work sessions" in current.text


@pytest.mark.parametrize(
    "text,count",
    [
        ("Can you plan my day? I'm totally booked today.", None),
        ("Could you plan my day tomorrow? One session.", 1),
        ("Please plan next week with one session.", 1),
    ],
)
def test_incomplete_or_unsupported_scope_does_not_default(chat, text, count):
    client, engine = chat
    engine.generate.return_value = reply(
        text, count, day="week" if "week" in text else "today"
    )
    result = ask(client, text).json()
    content = result["choices"][0]["message"]["content"]
    assert content.count("?") == 1
    if "tomorrow" in text or "next week" in text:
        assert "today or this week" in content
        engine.generate.assert_not_called()
    else:
        assert "How many work sessions" in content
    assert not result["tool_outcomes"]


def test_planner_disclosure_reflects_server_setting(chat):
    client, _ = chat
    assert (
        "user"
        in client.get("/v1/capabilities").json()["specialists"]["planner"][
            "cloud_input"
        ]
    )
    client.app.state.config.server.planning_interpreter = False
    assert (
        "cloud_input"
        not in client.get("/v1/capabilities").json()["specialists"]["planner"]
    )


@pytest.mark.parametrize(
    "response",
    [
        {"content": "not JSON"},
        {"content": '{"goal":"clarify"}'},
        {"content": "[]"},
        {**reply(), "tool_calls": [{"name": "item_store"}]},
        reply(count=True),
        reply(count=1.0),
        reply(count="1"),
        reply(count=-1),
        reply(count=8),
        reply(count=None),
        reply(count=2),
        reply(evidence_turn=True),
        reply(evidence_turn=2),
        reply(evidence_turn=9),
        reply(evidence="invented quote"),
        reply(mode="write"),
        reply(goal="delete"),
        reply(day="week"),
        reply(urls=["https://example.org"]),
    ],
)
def test_unsafe_or_unverified_model_output_asks_before_reading(chat, response):
    client, engine = chat
    engine.generate.return_value = response
    result = ask(client, "Plan my day", history=history(LIMIT)).json()
    text = result["choices"][0]["message"]["content"]
    assert text.count("?") == 1 and "session" in text
    assert not result["specialists"] and not result["tool_outcomes"]
    engine.generate.assert_called_once()


@pytest.mark.parametrize("stream", [False, True])
def test_timeout_is_bounded_and_the_next_request_stays_local(chat, monkeypatch, stream):
    client, engine = chat
    release = Event()
    monkeypatch.setattr(budget, "INTERPRETATION_SECONDS", 0.2)

    def stalled(*args, **kwargs):
        release.wait(10)
        return reply()

    engine.generate.side_effect = stalled
    try:
        result = ask(client, "Plan my day", stream, history=history(LIMIT))
        assert "session" in result.text and "?" in result.text
        assert "Suggested plan" not in result.text
        assert "Suggested plan" in ask(client, "Plan my day", request_id="next").text
        engine.generate.assert_called_once()
    finally:
        release.set()
