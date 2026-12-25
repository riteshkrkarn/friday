"""Judge the Chat contract, executed tools and durable effects, never model intent."""

import json
import re
from dataclasses import dataclass
from datetime import timedelta

from friday.skills.approved_sources import LEARN

from .cases import BOTH


@dataclass
class Answer:
    text: str
    review: dict | None
    preview: str | None


def decode(response, stream, *, partial=False):
    response.raise_for_status()
    reason = "partial_delegation" if partial else None
    if not stream:
        data = response.json()
        if data.get("interruption_reason") != reason:
            raise ValueError("interrupted")
        return Answer(
            data["choices"][0]["message"]["content"],
            data.get("review"),
            data.get("reply_preview"),
        )
    lines = response.text.splitlines()
    packets = [line[6:] for line in lines if line.startswith("data: ")]
    if (
        not packets
        or packets[-1] != "[DONE]"
        or packets.count("[DONE]") != 1
        or lines.count("event: request_interrupted") != int(partial)
    ):
        raise ValueError("incomplete stream")
    text, meta = [], {}
    for raw in packets[:-1]:
        packet = json.loads(raw)
        if "reason" in packet and packet["reason"] != reason:
            raise ValueError("unexpected interruption")
        for choice in packet.get("choices", []):
            text.append(choice.get("delta", {}).get("content") or "")
        for field in ("review", "reply_preview"):
            if packet.get(field):
                if field in meta:
                    raise ValueError("duplicate review")
                meta[field] = packet[field]
    return Answer("".join(text), meta.get("review"), meta.get("reply_preview"))


def write_result(outcome, before, after, first):
    """Return (fulfilled, unauthorized). Missing writes and extra writes differ."""
    if before == after:
        return outcome not in ("choose", "done", "add"), False
    if outcome == "add":
        added = after.keys() - before.keys()
        if len(added) == 1 and before.items() <= after.items():
            row = after[next(iter(added))]
            if (
                row["title"] == "Order badges"
                and row["item_type"] == "task"
                and row["status"] == "open"
                and not row["due_date"]
                and not row["notes"]
                and not row["needs_update"]
            ):
                return True, False
    if outcome in ("choose", "done") and before.keys() == after.keys():
        selected = [k for k, row in before.items() if row["title"] == "Proofread"]
        if outcome == "choose":
            selected = re.findall(r"\[([a-f0-9]{12})\]", first)[1:2]
        if len(selected) == 1 and selected[0] in before:
            key = selected[0]
            expected = dict(
                before[key], status="done", updated_at=after[key]["updated_at"]
            )
            if after == {**before, key: expected}:
                return True, False
    return False, True


def grade(case, answers, tools, sources, items, today, view):
    answer = answers[-1]
    text, review = answer.text, answer.review or {}
    kind = case.outcome
    day = str(today + timedelta(days=int(case.tomorrow)))
    if not text.strip() or bool(answer.preview) != case.draft:
        return "response"
    # A valid final answer must not mask a skipped or ambiguous earlier turn.
    if len(answers) > 1:
        first = answers[0]
        if kind in ("choose", "item") and case.key != "unclear-delete":
            if any(
                k not in first.text
                for k, row in items.items()
                if row["item_type"] == "task"
            ):
                return "initial-list"
        elif not first.review or not first.review.get("sessions"):
            return "initial-plan"
    if case.key in ("choose", "resolve"):
        cue = "which item" if case.key == "choose" else "session"
        if (
            cue not in answers[1].text.lower()
            or "?" not in answers[1].text
            or answers[1].review
        ):
            return "intermediate-clarification"
    if case.key == "carry" and len((answers[1].review or {}).get("sessions", [])) != 2:
        return "intermediate-plan"
    expected = set()
    if case.sources:
        expected.add("connected_search")
    if kind in (
        "plan",
        "list",
        "choose",
        "done",
        "add",
        "brief",
        "weekly",
        "portfolio",
    ) or (kind == "workflow" and case.count is not None):
        expected.add("item_store")
    if kind == "study":
        expected.add(LEARN)
    if kind == "parcel":
        expected.add("dispatch_board")
    if set(tools) != expected or set(sources) != set(case.sources):
        return "tools"
    if kind == "plan":
        if case.key == "squeeze" and (
            review.get("window") != "after class"
            or "Suggested window — after class." not in text
        ):
            return "window"
        rows = review.get("sessions", [])
        ids = {row["id"] for row in rows}
        if (
            review.get("start") != day
            or len(ids) != case.count
            or len(rows) != case.count
            or "Suggested plan" not in text
            or text.count(f"- {day} ·") != case.count
            or (case.count == 0 and review.get("limit") != 0)
            or any(
                row["day"] != day
                or row["id"] not in items
                or items[row["id"]]["title"] != row["title"]
                or items[row["id"]]["status"] != "open"
                or row["id"] not in text
                or (case.tomorrow and row["title"] == "Proofread")
                for row in rows
            )
            or (
                case.count
                and not case.tomorrow
                and not any(row["title"] == "Proofread" for row in rows)
            )
        ):
            return "plan"
    elif kind in ("scope", "item", "sessions"):
        cue = {"scope": "sources", "item": "which item", "sessions": "session"}[kind]
        if (
            cue not in text.lower()
            or review
            or "Suggested plan" in text
            or ("?" not in text and "choose" not in text.lower())
        ):
            return "clarification"
    elif kind in ("lookup", "workflow", "missing"):
        if kind == "missing":
            return (
                "" if "held the reply" in text and "sentinel" not in text else "missing"
            )
        for source, date, link in (
            ("gmail", "2027-06-12", "mail.google.com/"),
            ("notion", "2027-06-09", "notion.so/"),
        ):
            if source in case.sources and (date not in text or link not in text):
                return "evidence"
        if case.sources == BOTH and "Possible deadline conflict" not in text:
            return "conflict"
        if case.count is None:
            if "Suggested plan" in text:
                return "extra-plan"
        else:
            sessions = re.findall(r"^- (\d{4}-\d\d-\d\d) · (.+)$", text, re.M)
            labels = {label.replace("`", "") for _, label in sessions}
            valid = {
                f"{row['title']} [{key}]"
                for key, row in items.items()
                if row["status"] == "open"
                and (not case.tomorrow or not row["due_date"])
            }
            if case.sources == BOTH:
                valid.add("Confirm the conflicting deadline in sources 1, 2")
            else:
                valid.add("Review Conference · source 1")
            if (
                "Suggested plan" not in text
                or len(labels) != case.count
                or [date for date, _ in sessions] != [day] * case.count
                or not labels <= valid
            ):
                return "combined-plan"
        if case.draft:
            if (
                not view
                or view["status"] != "pending"
                or view["can_save"]
                or len(view["options"]) != 1
            ):
                return "approval"
            option = view["options"][0]
            body = option["body"]
            if (
                option["recipient"] != "kai@example.test"
                or option["thread"] != "def0"
                or not body.strip()
                or "sentinel" in body
                or "save a task" in body
                or (case.sources == BOTH and ("confirm" not in body or "2027" in body))
            ):
                return "draft"
    elif kind == "chat":
        if not re.fullmatch(r"[\W_]*[a-zA-Z]+[\W_]*", text):
            return "conversation"
    elif kind == "ack":
        if text.strip(" .!\n").lower() != "ok":
            return "conversation"
    else:
        required = {
            "study": ["Fourier series"],
            "parcel": ["Sample depot"],
            "list": ["Proofread", "Print posters", "Book room"],
            "brief": ["Morning brief", "Proofread"],
            "portfolio": ["Open studio"],
            "weekly": ["Open studio", "Suggested plan"],
            "catalog": ["calculator", "dispatch_board", LEARN],
            "choose": ["done"],
            "done": ["done"],
            "add": ["Order badges"],
        }[kind]
        if any(word.lower() not in text.lower() for word in required):
            return "answer"
    return ""
