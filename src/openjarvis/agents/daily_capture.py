"""A single explicit capture followed by optional read-only Today reports."""

import json
import re
from datetime import date, datetime

from openjarvis.agents._stubs import AgentResult
from openjarvis.agents.daily import reports_for, run_reports
from openjarvis.capture.quick_capture import extract_item_fields
from openjarvis.core.types import ToolCall
from openjarvis.prompt.time_context import resolve_timezone

CAPTURE = re.compile(
    r"\s*(?:please )?(?:quick )?capture"
    r"(?: (?:a )?(task|project|achievement|hackathon))?"
    r"\s*:\s*(.*)",
    re.I | re.S,
)
_UNCLEAR = re.compile(
    r"[?;\n]|\b(?:do not|don't|never|instead|remind|schedule|yesterday|next week|"
    r"monday|tuesday|wednesday|thursday|friday|saturday|sunday)\b|"
    r"\b(?:and|then) (?:create|add|save|send|show|capture|delete|update|set|mark)\b",
    re.I,
)
_DATE = re.compile(r"\b(?:tomorrow|today|\d{4}-\d\d-\d\d)\b", re.I)


def run_capture(executor, match, timezone, results):
    parts = re.split(r",? (?:and )?then ", match[2].strip(), maxsplit=1, flags=re.I)
    text = parts[0].strip()
    reports = reports_for(parts[1]) if len(parts) > 1 else []
    dates = _DATE.findall(text)
    question = (
        "Please give me one item and, optionally, an exact due date. "
        "For example, “Capture task: Submit lab due 2027-01-05”. "
        "I haven't saved anything."
    )
    if (
        not text
        or len(text) > 120
        or _UNCLEAR.search(text)
        or len(dates) > 1
        or (len(parts) > 1 and not reports)
        or (
            (dates or re.search(r"\bdue\b", text, re.I))
            and not re.search(
                r"\s+(?:due )?(?:today|tomorrow|\d{4}-\d\d-\d\d)[.!]?$", text, re.I
            )
        )
    ):
        return AgentResult(content=question, turns=0)
    _, zone = resolve_timezone(timezone)
    today = datetime.now(zone).date()
    fields, _ = extract_item_fields(text, today=today)
    if dates:
        if re.fullmatch(r"\d{4}-\d\d-\d\d", dates[0]):
            try:
                date.fromisoformat(dates[0])
            except ValueError:
                return AgentResult(content=question, turns=0)
        fields["title"] = re.sub(
            r"\s+(?:due )?(?:tomorrow|today|\d{4}-\d\d-\d\d)[.!]?$",
            "",
            text,
            flags=re.I,
        ).strip()
    else:
        fields["due_date"] = None
    if match[1]:
        fields["item_type"] = match[1].lower()
    if not fields["title"] or fields["title"].lower() in {"due", "today", "tomorrow"}:
        return AgentResult(content=question, turns=0)

    def invoke(action, **params):
        result = executor.execute(
            ToolCall(
                id="capture_" + action,
                name="item_store",
                arguments=json.dumps({"action": action, **params}),
            )
        )
        results.append(result)
        data = json.loads(result.content) if result.success else None
        if not result.metadata.get("_verified_item_source") or not isinstance(
            data, dict
        ):
            raise ValueError
        return data

    try:
        saved = invoke("add", **fields)
        reused = results[-1].metadata.get("deduplicated")
        live = invoke("get", id=saved["id"])
        if (
            not live.get("id")
            or live["id"] != saved["id"]
            or any(live.get(k) != fields[k] for k in ("title", "item_type", "due_date"))
        ):
            raise ValueError
    except (ValueError, KeyError, TypeError):
        return AgentResult(
            content="I couldn't verify the capture. Check Today before retrying. "
            "I stopped before any follow-up reports.",
            tool_results=results,
            turns=1,
            metadata={"daily_reports": True, "incomplete": True},
        )
    message = ("Already saved" if reused else "Saved") + (
        f" {live['item_type']} “{live['title']}” in Today (ID {live['id']})."
    )
    if live.get("due_date"):
        message += f" Due {live['due_date']}."
    outcome = run_reports(executor, reports, timezone, results)
    outcome.content = (message + "\n\n" + outcome.content).strip()
    return outcome
