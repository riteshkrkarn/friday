"""Handle explicit requests for Friday's read-only reports without a model."""

import json
import re
from datetime import datetime

from friday.agents._stubs import AgentResult
from friday.core.types import ToolCall
from friday.prompt.time_context import resolve_timezone
from friday.tools.daily import DAILY_ACTIONS

_REPORTS = {
    "hackathon_matches": (
        r"(?:confirmed )?hackathon matches|(?:matched|matching) hackathons|"
        r"hackathons (?:matching|that match) my (?:saved )?"
        r"(?:preferences|filters|profiles)"
    ),
    "possible_hackathons": r"possible hackathon matches|possible hackathons",
    "new_hackathon_matches": r"(?:latest|new) hackathon matches|hackathon alerts",
    "morning_brief": r"(?:daily|morning) brief(?:ing)?",
    "reminder_preview": r"reminders?|reminder preview|upcoming reminders",
    "suggestions": r"(?:today's )?suggestions",
    "reminder_activity": r"(?:scheduled )?reminder (?:activity|history)",
    "notifications": r"(?:unread )?(?:reminder )?notifications|unread reminders",
    "routine_suggestions": r"(?:pending |learned )?(?:rules|routine suggestions)",
}
_PREFIX = re.compile(
    r"^(?:please )?(?:(?:show|give|read|list|get|preview|open)(?: me)? |"
    r"what (?:is|are) |what's )?(?:my |the |today's )?"
)


def reports_for(text):
    text = " ".join(text.casefold().split()).rstrip(".!?").removesuffix(" please")
    if text in {"what needs my attention today", "daily overview"}:
        return ["morning_brief", "reminder_preview", "notifications"]
    if text in {"what do you suggest", "what do you suggest today"}:
        return ["suggestions"]
    actions = []
    for part in re.split(r",\s*(?:and )?| (?:and then |and |then )", text):
        term = _PREFIX.sub("", part, count=1)
        match = next((k for k, p in _REPORTS.items() if re.fullmatch(p, term)), None)
        if not match:
            return []
        if match not in actions:
            actions.append(match)
    return actions


def run_reports(executor, actions, timezone, results, *, report_day=""):
    _, zone = resolve_timezone(timezone)
    day = report_day or datetime.now(zone).date().isoformat()
    parts = []
    failed = []
    for action in actions:
        label = DAILY_ACTIONS[action]
        call = ToolCall(
            id=action,
            name="item_store",
            arguments=json.dumps({"action": action, "date": day}),
        )
        result = executor.execute(call)
        results.append(result)
        try:
            if not result.success or not result.metadata.get("_verified_item_source"):
                raise ValueError
            payload = json.loads(result.content)
            if (
                payload["report"] != action
                or payload["date"] != day
                or not isinstance(payload["text"], str)
                or not payload["text"].strip()
            ):
                raise ValueError
            parts.append(f"**{label}**\n\n" + payload["text"])
        except (TypeError, KeyError, ValueError):
            result.success = False
            failed.append(label)
    if failed:
        parts.append(
            "I couldn't load " + ", ".join(failed) + ". You can retry this request."
        )
    return AgentResult(
        content="\n\n".join(parts),
        tool_results=results,
        turns=1,
        metadata={"daily_reports": True, "incomplete": bool(failed)},
    )
