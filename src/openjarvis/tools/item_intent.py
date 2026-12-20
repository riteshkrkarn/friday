"""A shared description of explicit item outcomes for execution and reporting."""

from __future__ import annotations

import re
from dataclasses import dataclass

from openjarvis.core.types import Message, Role

_ID = re.compile(r"[a-f0-9]{12}", re.I)
_TARGET = re.compile(r"(?:(?:my|the) )?(?:(tasks?|items?|projects?|achievements?|hackathons?) )?(.+)", re.I)
_STATUS = re.compile(r"(?:mark|set|move|change|update) (.+?) (?:as |to )?(done|completed?|open|in progress|archived)", re.I)
_VERB = re.compile(r"(complete|finish|reopen|archive|delete|remove|erase) (.+)", re.I)
_REFERENCE = re.compile(r"(it|this|that|(?:the )?(first|second|third|fourth|fifth|last))(?: (?:one|task|item|project))?", re.I)
_DAY = re.compile(r"(?:make|set|move) (.+?) (?:due |due on |to )(\d{4}-\d{2}-\d{2}|today|tomorrow|monday|tuesday|wednesday|thursday|friday|saturday|sunday)", re.I)
_ORDINAL = {"first": 0, "second": 1, "third": 2, "fourth": 3, "fifth": 4, "last": -1}


@dataclass(frozen=True)
class ItemIntent:
    action: str
    targets: tuple[str, ...]
    kind: str = ""
    status: str = ""
    due: str = ""
    question: str = ""

    def match(self, item_id: str, title: str, kind: str) -> str | None:
        if self.kind and kind != self.kind:
            return None
        for target in self.targets:
            actual = item_id if _ID.fullmatch(target) else title
            if target.casefold() == actual.casefold():
                return target.casefold()
        return None

    def accepts(self, action: str, params: dict) -> bool:
        if self.question or action != self.action:
            return False
        if action == "delete":
            return True
        fields = {key: params[key] for key in
                  ("title", "item_type", "status", "due_date", "needs_update", "notes") if key in params}
        expected = {"status": self.status} if self.status else {"due_date": self.due}
        return fields == expected


def _previous_target(turns: list[Message], ordinal: str) -> str:
    from openjarvis.agents.working_context import WorkingContext

    if not turns or turns[-1].role != Role.ASSISTANT:
        return ""
    state = WorkingContext.from_turns(turns[-1:])
    if ordinal:
        # Only an ordered display with one ID per line supports selection by position.
        lines = [line for line in turns[-1].text.splitlines() if line.strip()]
        rows = [re.findall(r"\b[a-f0-9]{12}\b", line, re.I) for line in lines
                if re.match(r"^\s*(?:[-*]|\d+[.)])\s", line)]
        if not rows or any(len(row) != 1 for row in rows) or len(rows) != len(state.candidates):
            return ""
        index = _ORDINAL[ordinal]
        return state.candidates[index] if index < len(rows) else ""
    if state.candidates:
        return state.candidates[0] if len(state.candidates) == 1 else ""
    previous = next((m.text for m in reversed(turns) if m.role == Role.USER), "")
    match = re.search(r"(?:\btask (?:called|named)|^I am working on|^show me task) "
                      r"([\w -]{1,120})[.!?]*\s*$", previous, re.I)
    if match and not re.search(r"\b(?:and|or|instead|due|not)\b", previous[match.start():], re.I):
        return match[1].strip()
    return ""


def item_intent(text: str, turns: list[Message], timezone: str = "") -> ItemIntent | None:
    """Interpret a complete command. Leave compound requests to the regular planner."""
    from datetime import datetime, timedelta

    from openjarvis.prompt.time_context import resolve_timezone

    body = " ".join(text.split()).rstrip(".!?")
    body = re.sub(r"^(?:(?:friday|please|actually|correction|can you|could you|would you)[,:]? )+", "", body, flags=re.I)
    body = re.sub(r" instead(?: and (?:leave|keep) [\w -]+ open)?$", "", body, flags=re.I)
    status, due, action = "", "", "update"
    if match := _STATUS.fullmatch(body):
        subject = match[1]
        status = match[2].lower().replace(" ", "_")
        if status.startswith("complete"):
            status = "done"
    elif match := _VERB.fullmatch(body):
        subject = match[2]
        verb = match[1].lower()
        if verb in ("delete", "remove", "erase"):
            action = "delete"
        else:
            status = {"archive": "archived", "reopen": "open"}.get(verb, "done")
    elif match := _DAY.fullmatch(body):
        subject, due = match[1], match[2].lower()
        _, zone = resolve_timezone(timezone)
        today = datetime.now(zone).date()
        if due in ("today", "tomorrow"):
            due = (today + timedelta(days=int(due == "tomorrow"))).isoformat()
        elif due.isalpha():
            return ItemIntent(action, (), question=f"Which date do you mean by {due.title()}?")
    else:
        return None
    kind = ""
    if ref := _REFERENCE.fullmatch(subject):
        selected = _previous_target(turns, (ref[2] or "").lower())
        if not selected:
            return ItemIntent(action, (), question="Which item do you mean? Please provide its title or ID.")
        kind = "task" if subject.lower().endswith(" task") else ""
        targets = [selected]
    else:
        target = _TARGET.fullmatch(subject)
        if not target or re.search(r"\b(?:not|except|or|unless|without|but|then)\b", subject, re.I):
            return None
        category = (target[1] or "").lower()
        kind = category.rstrip("s") if category not in ("item", "items") else ""
        names = target[2]
        if re.search(r"\b(?:it|this|that|them|all|both|everything|my task|the task)\b", names, re.I):
            return None
        if names.casefold() in {"item", "task", "project", "achievement", "hackathon"}:
            return None
        # Never split a single quoted title such as "Research and development".
        if category.endswith("s"):
            targets = re.findall(r'"([^"]+)"', names)
            if not targets:
                targets = re.split(r"\s*,\s*(?:and\s+)?|\s+and\s+", names, flags=re.I)
            elif not re.fullmatch(r'"[^"]+"(?:\s*(?:,|and)\s*"[^"]+")*', names, re.I):
                return None
        elif re.search(r"\band\b|,", names, re.I) and not re.fullmatch(r'"[^"]+"', names):
            return None
        else:
            targets = [names.strip("\"'")]
    targets = [t.strip() for t in targets]
    if not 1 <= len(targets) <= 5 or any(not t or len(t) > 150 for t in targets):
        return None
    return ItemIntent(action, tuple(dict.fromkeys(targets)), kind, status, due)
