"""Friday checks references and constraints, then writes the user-facing answer."""

from __future__ import annotations

import re
from collections import Counter
from datetime import timedelta
from urllib.parse import urlsplit

from .planning import Proposal, Review
from .research import Research, passages, supported_deadline
from .routing import Objective
from .sources import Evidence, Record


def literal(text: str) -> str:
    """Keep user and page data inside one Markdown code span."""
    text = re.sub(r"[\x00-\x1f\x7f\u202a-\u202e\u2066-\u2069]+", " ", text)
    return "\x60" + text.replace("\x60", "’").strip() + "\x60"


def reviewed(
    plan: Objective, report: Review, ledger: dict[str, Evidence], portfolio=False
):
    end = plan.day + timedelta(days=plan.days)
    rows = [
        item
        for evidence in ledger.values()
        for item in evidence.records
        if (
            item.status == "done" and item.kind != "task"
            if portfolio
            else item.status in ("open", "in_progress")
            and (item.due is None or item.due < end)
        )
    ]
    index = {r.id: r for r in rows}
    if (
        len(index) != len(rows)
        or len(report.ids) != len(rows)
        or set(report.ids) != set(index)
    ):
        raise ValueError("Incomplete or conflicting review")
    return tuple(index[i] for i in report.ids)


def describe(item: Record) -> str:
    label = literal(item.title)
    if item.kind == "source":
        return label
    return f"{label} [{item.id}]"


def review_lines(records, portfolio=False):
    lines = []
    for item in records[:8]:
        if portfolio:
            tip = (
                "Add an outcome and a demo link"
                if item.kind == "project"
                else "Record your contribution and its result"
            )
            lines.append(f"- {describe(item)} — {tip}.")
        else:
            due = f"due {item.due}" if item.due else "no due date"
            status = item.status.replace("_", " ")
            lines.append(f"- {describe(item)} — {status}, {due}.")
    if len(records) > 8:
        lines.append(f"Showing 8 of {len(records)} matching items.")
    return lines


def research_lines(plan: Objective, report: Research, ledger: dict[str, Evidence]):
    if len(report.findings) != len(ledger) or {
        f.source for f in report.findings
    } != set(ledger):
        raise ValueError("Page coverage mismatch")
    lines = []
    candidates = []
    deadlines = []
    for result in report.findings:
        key = result.source
        lines_for_page = passages(ledger[key].page)
        host = urlsplit(plan.urls[int(key) - 1]).hostname
        lines.append(f"**Source {key}** · {literal(host)}")
        seen = set()
        due = None
        for label, number in (
            ("Deadline", result.deadline),
            ("Eligibility", result.eligibility),
            ("Excerpt", result.excerpt),
        ):
            if number is None and label != "Excerpt":
                lines.append(f"- {label} not identified in the excerpt.")
                continue
            if type(number) is not int or not 0 <= number < len(lines_for_page):
                raise ValueError("Invalid citation")
            quote = lines_for_page[number]
            if label == "Deadline":
                due = supported_deadline(lines_for_page, number)
            if number not in seen:
                lines.append(f"- {label} · {literal(quote)}")
                seen.add(number)
        if due is not None:
            deadlines.append((due, key))
        elif result.deadline is not None:
            lines.append("- The deadline needs confirmation before planning.")
        if due is not None and due < plan.day:
            lines.append("- This date has passed. Check for an extension.")
        else:
            candidates.append(
                Record(f"source-{key}", f"Review source {key}", "source", "open", due)
            )
    if len(plan.urls) > 1:
        missing = len(plan.urls) - len(deadlines)
        if deadlines:
            ordered = sorted(deadlines)
            dates = " · ".join(f"Source {key} ({due})" for due, key in ordered)
            lines.append(f"**Reported deadlines, earliest first**\n{dates}")
        if missing:
            lines.append(
                f"No single verifiable ISO deadline for {missing} "
                "of the requested sources."
            )
    return lines, tuple(candidates)


def proposal_lines(plan: Objective, proposal: Proposal, records: tuple[Record, ...]):
    # In deadline order, an item fits iff the earliest unused slot is in
    # time. Check the selection independently of the planner's spacing.
    limits = plan.daily_limits or (plan.sessions,) * plan.days
    slots = [
        plan.day + timedelta(days=i)
        for i, count in enumerate(limits)
        for _ in range(count)
    ]
    selected = []
    blocked = 0
    for item in records:
        if len(selected) == plan.sessions:
            break
        if item.due and slots[len(selected)] > max(item.due, plan.day):
            blocked += 1
            continue
        selected.append(item)
    if len(proposal.sessions) != len(selected) or proposal.waiting != len(
        records
    ) - len(selected):
        raise ValueError("Invalid capacity")
    counts = Counter(s.day for s in proposal.sessions)
    if any(counts[plan.day + timedelta(days=i)] > cap for i, cap in enumerate(limits)):
        raise ValueError("Exceeded daily availability")
    if proposal.crowded != tuple(day for day, n in counts.items() if n > 1):
        raise ValueError("Incorrect conflict count")
    lines = []
    end = plan.day + timedelta(days=plan.days)
    for session, item in zip(proposal.sessions, selected, strict=True):
        if (
            session.record_id != item.id
            or not plan.day <= session.day < end
            or item.due
            and session.day > max(plan.day, item.due)
        ):
            raise ValueError("Unknown item or invalid session date")
        overdue = " · overdue" if item.due and item.due < plan.day else ""
        lines.append(f"- {session.day} · {describe(item)}{overdue}")
    for day in proposal.crowded:
        lines.append(f"{counts[day]} sessions fall on {day}. Check your availability.")
    if not plan.sessions:
        lines.append("Keeping this time free as requested.")
    if blocked:
        subject = "1 item" if blocked == 1 else f"{blocked} items"
        lines.append(
            f"{subject} cannot fit before the deadline. Review the workload above."
        )
    if proposal.waiting:
        subject = (
            "1 item remains"
            if proposal.waiting == 1
            else f"{proposal.waiting} items remain"
        )
        lines.append(f"{subject} outside this plan.")
    return lines
