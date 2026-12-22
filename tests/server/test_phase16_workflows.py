"""Combined private lookups, workload review and explicitly approved Gmail drafts."""

import base64
import json
import threading
from datetime import date
from email import policy
from email.parser import BytesParser
from unittest.mock import MagicMock
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
from fastapi.testclient import TestClient

from openjarvis.agents.specialists import replies
from openjarvis.connectors import chat_sources, gmail, oauth
from openjarvis.connectors._stubs import Document
from openjarvis.tools.item_store import ItemStore
from tests.server.test_phase6_reports import ask
from tests.server.test_phase13_sources import (
    active,
    app_pair,  # noqa: F401
    index,
    profile,  # noqa: F401
)

Q = "Compare Gmail and Notion, plan around my available time and draft a reply."
PATH = "/v1/chat/replies/"
ACCESS = "/v1/connectors/gmail/"
ACCOUNT = "student@example.test"
FROM = "Kai <kai@example.test>"
PARENT = "<hello@example.test>"
API = gmail._GMAIL_API_BASE


def mail(count=1, author=FROM, reply_to=""):
    chat_sources.configure(
        "gmail", chat_sources.state("gmail")["link"], ["INBOX"], False
    )
    docs = [
        Document(
            doc_id=f"gmail:abc{i}",
            source="gmail",
            source_id=f"abc{i}",
            doc_type="email",
            title="Conference",
            author=author,
            thread_id=f"def{i}",
            content="Submission deadline 2027-06-12. Private sentinel.",
            metadata={
                "labels": ["INBOX"],
                "reply_to": reply_to,
                "rfc_message_id": PARENT,
            },
        )
        for i in range(count)
    ]
    connector = MagicMock()
    connector.sync.return_value = docs
    chat_sources.sync("gmail", connector, threading.Event())


@pytest.fixture
def chat(request, tmp_path):
    app, engine = request.getfixturevalue("app_pair")
    active()
    mail()
    index("notion")
    with ItemStore(str(tmp_path / "today.db")) as db:
        db.add_item("Read paper", "task", due_date=date.today().isoformat())
        db.add_item("Check figures", "task")
    with TestClient(app) as client:
        yield client, engine


def preview(c, text=Q, request_id="review"):
    data = ask(c, text, request_id=request_id).json()
    assert data["reply_preview"], data
    path = PATH + data["reply_preview"]
    view = c.get(path).raise_for_status().json()
    return path, view


def decision(view, action="save", i=0):
    dest = view["options"][i].copy()
    body = dest.pop("body")
    return dict(approved=True, index=i, destination=dest, body=body, action=action)


def allow(c, monkeypatch):
    monkeypatch.setattr(chat_sources, "gmail_account", lambda _: ACCOUNT)
    c.app.state.reply_reviews.allow(
        {
            "scope": " ".join(replies.SCOPES),
            "access_token": "compose-only",
            "expires_in": 3600,
        },
        chat_sources.state("gmail")["link"],
    )


def original():
    return dict(
        id="abc0",
        threadId="def0",
        labelIds=["INBOX"],
        payload={
            "headers": [
                {"name": k, "value": v}
                for k, v in (
                    ("From", FROM),
                    ("Subject", "Conference"),
                    ("Message-ID", PARENT),
                )
            ]
        },
    )


@pytest.mark.parametrize("stream", [True, False])
def test_connected_plan_and_local_draft(chat, stream):
    c, engine = chat
    memory = MagicMock()
    c.app.state.memory_service = memory
    before = c.get("/v1/items").json()
    response = ask(
        c,
        Q,
        stream,
        history=[
            {"role": "user", "content": "I can only do one session today."},
            {"role": "assistant", "content": "Understood."},
        ],
    )
    if stream:
        packets = [
            json.loads(s[6:])
            for s in response.text.splitlines()
            if s.startswith("data: {") and '"reply_preview"' in s
        ]
        assert len(packets) == 1
        token = packets[0]["reply_preview"]
        content = packets[0]["choices"][0]["delta"]["content"]
    else:
        data = response.json()
        token = data["reply_preview"]
        content = data["choices"][0]["message"]["content"]
        assert [t["tool"] for t in data["tool_outcomes"]] == [
            "connected_search",
            "connected_search",
            "item_store",
            "item_store",
        ]
    assert content.startswith("**Connected sources**")
    assert "mail.google.com" in content and "notion.so" in content
    assert "up to 1 session" in content and "Read paper" in content
    assert "Suggested plan" in content and "Possible deadline conflict" in content
    assert content.count(f"- {date.today()} ·") == 1
    assert token, content
    path = PATH + token
    view = c.get(path).raise_for_status().json()
    assert not view["can_save"]
    choice = view["options"][0]
    assert choice["recipient"] == "kai@example.test" and choice["thread"] == "def0"
    assert "confirm" in choice["body"] and "2027" not in choice["body"]
    assert "sentinel" not in choice["body"] and "save a task" not in choice["body"]
    assert c.post(path, json=decision(view)).status_code == 409
    assert c.post(path, json=decision(view, "local")).json()["status"] == "local"
    assert c.get("/v1/items").json() == before
    engine.generate.assert_not_called()
    memory.submit.assert_not_called()


def test_save_does_not_send_or_repeat(chat, monkeypatch, respx_mock):
    c, _ = chat
    allow(c, monkeypatch)
    path, view = preview(c)
    post = respx_mock.post(API + "/drafts").respond(json={"id": "d1"})
    get = respx_mock.get(API + "/messages/abc0").respond(json=original())
    body = decision(view)
    body["body"] = "Thank you!\nCould you confirm the deadline?"
    assert c.post(path, json={**body, "approved": False}).status_code == 409
    assert c.post(path, json={**body, "action": "send"}).status_code == 422
    assert (
        c.post(
            path,
            json={
                **body,
                "destination": {
                    **body["destination"],
                    "recipient": "different@example.test",
                },
            },
        ).status_code
        == 409
    )
    assert not respx_mock.calls
    for _ in range(2):
        response = c.post(path, json=body)
        assert response.json()["status"] == "saved", response.text
    assert get.call_count == post.call_count == 1
    request = post.calls.last.request
    assert request.headers["authorization"] == "Bearer compose-only"
    packet = json.loads(request.content)["message"]
    assert packet["threadId"] == "def0"
    msg = BytesParser(policy=policy.default).parsebytes(
        base64.urlsafe_b64decode(packet["raw"])
    )
    assert msg["To"] == "kai@example.test" and msg["Subject"] == "Conference"
    assert msg["References"] == msg["In-Reply-To"] == PARENT
    assert not msg["Bcc"] and not msg["Cc"]
    assert msg.get_content().strip().replace("\r\n", "\n") == body["body"]
    assert "compose-only" not in str(response.json())
    assert len(respx_mock.calls) == 2


@pytest.mark.parametrize("variant", ["wrong_account", "scope", "ok"])
def test_separate_ephemeral_permission(chat, monkeypatch, variant):
    c, _ = chat
    original_tokens = chat_sources.credentials("gmail")
    monkeypatch.setattr(oauth, "get_client_credentials", lambda _: ("client", "secret"))
    exchange = MagicMock(
        return_value={
            "access_token": "separate",
            "expires_in": 600,
            "scope": " ".join(replies.SCOPES)
            + (" extra" if variant == "scope" else ""),
        }
    )
    monkeypatch.setattr(oauth, "_exchange_token", exchange)
    monkeypatch.setattr(
        chat_sources,
        "gmail_account",
        lambda _: "someone@example.test" if variant == "wrong_account" else ACCOUNT,
    )
    start = ACCESS + "oauth/start?drafts=true"
    assert c.get(start, follow_redirects=False).status_code == 409
    params = parse_qs(urlsplit(c.post(start).json()["url"]).query)
    assert params["access_type"] == ["online"]
    assert set(params["scope"][0].split()) == set(replies.SCOPES)
    assert params["login_hint"] == [ACCOUNT]
    payload = dict(state=params["state"][0], code="test")
    callback = ACCESS + "oauth/callback"
    result = c.get(callback, params=payload)
    assert result.status_code == (200 if variant == "ok" else 400)
    assert c.get(callback, params=payload).status_code == 400
    exchange.assert_called_once()
    assert chat_sources.credentials("gmail") == original_tokens
    assert c.get(ACCESS + "drafts/access").json()["enabled"] == (variant == "ok")
    assert "separate" not in result.text
    assert not c.delete(ACCESS + "drafts/access").json()["enabled"]


@pytest.mark.parametrize(
    "change", ["gmail", "notion", "revoke", "expired", "policy", "discard"]
)
def test_recheck_before_approval(chat, monkeypatch, respx_mock, change):
    c, _ = chat
    allow(c, monkeypatch)
    path, view = preview(c)
    service = c.app.state.reply_reviews
    if change in ("gmail", "notion"):
        chat_sources.clear(change)
    elif change == "revoke":
        c.delete(ACCESS + "drafts/access").raise_for_status()
    elif change == "policy":
        policy_check = MagicMock()
        policy_check.check.side_effect = lambda agent, cap, name: (
            name != "gmail_create_draft"
        )
        monkeypatch.setattr(service.executor, "_capability_policy", policy_check)
    elif change == "discard":
        assert c.delete(path).json()["status"] == "discarded"
    else:
        service.grant = (service.grant[0], 0, "expired")
    assert c.post(path, json=decision(view)).status_code == 409
    assert not respx_mock.calls


@pytest.mark.parametrize("change", ["cancel", "changed", "label", "expired", "headers"])
def test_changes_during_preflight_prevent_write(chat, monkeypatch, respx_mock, change):
    c, _ = chat
    allow(c, monkeypatch)
    path, view = preview(c)

    def check(request):
        record = original()
        if change == "cancel":
            c.app.state.reply_reviews.discard(path.split("/")[-1])
        elif change == "changed":
            record["threadId"] = "different"
        elif change == "label":
            record["labelIds"] = []
        elif change == "headers":
            record["payload"]["headers"].append(
                {"name": "Reply-To", "value": "other@example.test"}
            )
        else:
            c.app.state.reply_reviews.revoke()
        return httpx.Response(200, json=record)

    respx_mock.get(API + "/messages/abc0").mock(side_effect=check)
    assert c.post(path, json=decision(view)).status_code == 409
    assert len(respx_mock.calls) == 1


def test_lost_receipt_never_replays_after_retry_or_restart(
    chat, monkeypatch, respx_mock
):
    c, _ = chat
    allow(c, monkeypatch)
    path, view = preview(c)
    respx_mock.get(API + "/messages/abc0").respond(json=original())
    post = respx_mock.post(API + "/drafts").mock(side_effect=httpx.ReadTimeout("lost"))
    assert c.post(path, json=decision(view)).json()["status"] == "unknown"
    assert c.post(path, json=decision(view)).json()["status"] == "unknown"
    c.app.state.reply_reviews.previews.clear()
    second, repeated = preview(c)
    assert second != path
    assert c.post(second, json=decision(repeated)).json()["status"] == "unknown"
    assert post.call_count == 1
    journal = (oauth._CONNECTORS_DIR / "reply-attempts.db").read_bytes()
    assert b"example.test" not in journal and b"Conference" not in journal


def test_partial_and_retry(chat, respx_mock):
    c, engine = chat
    chat_sources.clear("notion")
    result = ask(c, Q).json()
    text = result["choices"][0]["message"]["content"]
    assert "Private sentinel" in text and "Notion" in text and "Read paper" in text
    assert result["interruption_reason"] and not result["reply_preview"]
    index("notion")
    retry = ask(c, Q).json()
    assert retry["reply_preview"] and not retry["interruption_reason"]
    assert not respx_mock.calls
    engine.generate.assert_not_called()


def test_no_replay_of_source_records_and_semantic_selection(chat):
    c, engine = chat
    previous = ask(c, Q).json()["choices"][0]["message"]
    engine.generate.return_value = {
        "content": json.dumps(
            {
                "source": "gmail",
                "query": "conference",
                "plan": "none",
                "reply": True,
            }
        )
    }
    message = (
        "Dig out the conference invitation in my inbox "
        "and prepare a response for review."
    )
    data = ask(c, message, history=[previous], request_id="fresh").json()
    assert data["reply_preview"] and "notion.so" not in str(data)
    assert [t["tool"] for t in data["tool_outcomes"]] == ["connected_search"]
    engine.generate.assert_called_once()
    assert "Private sentinel" not in str(engine.generate.call_args)
    assert "tools" not in engine.generate.call_args.kwargs


@pytest.mark.parametrize(
    "text",
    [
        "Don't check Gmail or Notion. Plan my day and draft a reply.",
        "Check my Gmail but skip Notion. Plan my day and draft a reply.",
        "Do not use tools to check Gmail and plan my day.",
    ],
)
def test_restricted_requests_do_not_read(chat, text):
    c, engine = chat
    data = ask(c, text).json()
    assert not data["tool_outcomes"] and not data["reply_preview"]
    engine.generate.assert_not_called()


def test_untrusted_model_cannot_request_a_send_or_an_extra_source(chat):
    c, engine = chat
    engine.generate.return_value = {
        "content": json.dumps(
            {
                "source": "both",
                "query": "conference",
                "plan": "today",
                "reply": True,
                "send": True,
            }
        )
    }
    data = ask(
        c, "Consider my conference invitation in Gmail and draft a reply."
    ).json()
    assert not data["tool_outcomes"] and not data["reply_preview"]


def test_multiple_messages_require_selection_and_unsafe_headers_are_skipped(chat):
    c, _ = chat
    mail(2)
    path, view = preview(c)
    assert len(view["options"]) == 2
    choice = decision(view, "local", i=1)
    result = c.post(path, json=choice).json()
    assert result["options"][0]["thread"] == choice["destination"]["thread"]
    mail(reply_to="Kai <kai@example.test>\nBcc: hidden@example.test")
    assert not ask(c, Q, request_id="other").json()["reply_preview"]


def test_opt_out_and_zero_capacity(chat):
    c, engine = chat
    text = (
        "Locally check my email and notes, plan my day in zero sessions "
        "and draft a reply."
    )
    result = ask(c, text).json()
    assert result["reply_preview"]
    assert "Keeping this time free" in result["choices"][0]["message"]["content"]
    engine.generate.assert_not_called()


def test_duration_followup_rechecks_both_sources(chat):
    c, engine = chat
    text = (
        "I have two hours today. Check Gmail and Notion, plan my day and draft a reply."
    )
    first = ask(c, text).json()
    assert not first["tool_outcomes"]
    assert "How many sessions" in first["choices"][0]["message"]["content"]
    history = [{"role": "user", "content": text}, first["choices"][0]["message"]]
    revised = ask(
        c, "Make it one session.", request_id="revised", history=history
    ).json()
    assert revised["reply_preview"], revised
    assert "up to 1 session" in revised["choices"][0]["message"]["content"]
    assert len(revised["tool_outcomes"]) == 4


def test_unrelated_deadlines_are_not_reported_as_conflicts(chat):
    c, _ = chat
    mail(2)
    result = ask(c, Q).json()
    text = result["choices"][0]["message"]["content"]
    assert "kept their dates separate" in text and "deadline conflict" not in text


def test_preview_expiry_and_changed_source_during_workload(chat, monkeypatch):
    c, engine = chat
    path, view = preview(c)
    service = c.app.state.reply_reviews
    service.previews[path.split("/")[-1]].deadline = 0
    assert c.get(path).status_code == 409
    assert c.post(path, json=decision(view, "local")).status_code == 409
    original_execute = service.executor.execute

    def execute(call, **kwargs):
        if call.name == "item_store":
            chat_sources.clear("notion")
        return original_execute(call, **kwargs)

    monkeypatch.setattr(service.executor, "execute", execute)
    result = ask(c, Q, request_id="other").json()
    assert not result["reply_preview"]
    assert "access changed" in str(result)
    assert "sentinel" not in str(result)
    engine.generate.assert_not_called()


def test_implicit_combination_uses_semantic_steps_with_host_bound_inputs(chat):
    c, engine = chat
    engine.generate.return_value = {
        "content": json.dumps(
            {
                "source": "both",
                "query": "conference",
                "plan": "today",
                "reply": True,
            }
        )
    }
    text = (
        "Go over my conference correspondence and notes. How should I spend "
        "today and what could I say back?"
    )
    data = ask(c, text).json()
    assert data["reply_preview"] and "Suggested plan" in str(data)
    assert "Private sentinel" not in str(engine.generate.call_args)
    assert "tools" not in engine.generate.call_args.kwargs
    engine.generate.assert_called_once()
