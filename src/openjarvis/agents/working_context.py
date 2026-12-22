"""Reconstruct working state from one conversation, without a shared chat cache."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Sequence

from openjarvis.core.types import Message, Role

ITEM_ID = re.compile(r"(?<![a-zA-Z0-9])[a-f0-9]{12}(?![a-zA-Z0-9])", re.I)
_DIRECTIVE = re.compile(
    r"\b(?:never|avoid|except|unless|only|must|don't|do not|without|deadline|due|"
    r"prefer|instead|correction|actually|rather than|leave|keep|always|remember)\b",
    re.I,
)
_GOAL = re.compile(
    r"^\s*(?:please\s+)?(?:i (?:need|want|plan) to|our goal|goal|new topic|"
    r"help me|plan|compare|find|research|prepare|summari[sz]e|review|"
    r"create|write|organize)\b",
    re.I,
)
_RESET = re.compile(r"^\s*(?:new topic|start over|forget that|change of plans)\b", re.I)
_QUESTION = re.compile(r"[^.!?\n]{1,240}\?")
ORDINAL = re.compile(
    r"(?:the )?(first|second|third|fourth|fifth|sixth|seventh|last)"
    r"(?: (?:one|task|item|project|session))?",
    re.I,
)
_POSITIONS = "first second third fourth fifth sixth seventh".split()


def ordered_ids(text: str) -> tuple[str, ...]:
    """One unambiguous list. In a plan, use sessions, not the source inventory."""
    if "**Suggested plan**" in text:
        text = text.split("**Suggested plan**", 1)[1].split("\n\n", 1)[0]
    rows = [
        ITEM_ID.findall(line)
        for line in text.splitlines()
        if re.match(r"^\s*(?:[-*]|\d+[.)])\s", line)
    ]
    if not rows or any(len(row) != 1 for row in rows):
        return ()
    ids = tuple(row[0].lower() for row in rows)
    if len(set(ids)) != len(ids) or len(ITEM_ID.findall(text)) != len(ids):
        return ()
    return ids


def select_id(ids: tuple[str, ...], ordinal: str) -> str:
    if not ids:
        return ""
    if ordinal.lower() == "last":
        return ids[-1]
    index = _POSITIONS.index(ordinal.lower())
    return ids[index] if index < len(ids) else ""


@dataclass(frozen=True)
class WorkingContext:
    """Message numbers use the same user/assistant numbering as conversation_history."""

    objective: int | None
    constraints: tuple[int, ...]
    candidates: tuple[str, ...]
    question: str
    last_answer: int
    day: date | None = None
    active: tuple[Message, ...] = field(default=(), repr=False)
    ordered: tuple[str, ...] = ()
    carried_limit: int | None = None

    @classmethod
    def from_turns(
        cls, turns: Sequence[Message], *, now: datetime | None = None
    ) -> WorkingContext:
        objective = None
        constraints = []
        candidates: tuple[str, ...] = ()
        question = ""
        last_answer = 0
        position = 0
        active = []
        carried_limit = None
        today = now.date() if now else None
        for turn in turns:
            if turn.role not in (Role.USER, Role.ASSISTANT):
                continue
            position += 1
            body = turn.text
            stamp = turn.metadata.get("timestamp_ms")
            if now and stamp is not None:
                sent = datetime.fromtimestamp(stamp / 1000, now.tzinfo).date()
                if sent != today:
                    # A relative day belongs to the turn it came from. Only an
                    # explicit limit for yesterday's tomorrow can still apply.
                    if turn.role == Role.USER and sent == today - timedelta(days=1):
                        from openjarvis.agents.specialists.availability import (
                            statements,
                        )

                        if _RESET.search(body):
                            carried_limit = None
                        for limit in statements(body):
                            if limit.period == "tomorrow":
                                carried_limit = limit.count
                    continue
            if turn.role == Role.USER:
                if _RESET.search(body):
                    candidates, question, objective = (), "", None
                    constraints.clear()
                    active.clear()
                    carried_limit = None
                if not objective or _GOAL.search(body):
                    objective = position
                if _DIRECTIVE.search(body):
                    constraints.append(position)
                # A reply closes the prior question. A subsequent clarification
                # can reopen it. Never promote assistant prose into instructions.
                question = ""
            else:
                last_answer = position
                questions = _QUESTION.findall(body) if "?" in body else []
                question = questions[-1].strip() if questions else ""
            ids = tuple(dict.fromkeys(value.lower() for value in ITEM_ID.findall(body)))
            if ids:
                candidates = ids
            active.append(turn)
        ordered = (
            ordered_ids(active[-1].text)
            if active and active[-1].role == Role.ASSISTANT
            else ()
        )
        return cls(
            objective,
            tuple(constraints),
            candidates,
            question,
            last_answer,
            today,
            tuple(active),
            ordered,
            carried_limit,
        )

    def index_note(self) -> str:
        """Only emit pointers, never user or retrieved text in the system role."""
        if not self.objective:
            return ""
        refs = ", ".join(map(str, self.constraints[-8:])) or "none identified"
        open_question = (
            f" Answer {self.last_answer} asked a question." if self.question else ""
        )
        return (
            "\n\nEarlier conversation (user and assistant turns only, numbered "
            f"from 1): goal in turn {self.objective}, constraints or corrections "
            f"in turns {refs}.{open_question} Check these sources when relevant. "
            "The latest request takes precedence. After each tool, check "
            "prerequisites and report unresolved steps."
        )


def retained_answer_details(text: str) -> str:
    """Keep IDs and the last question from the omitted part in the same role."""
    ids = list(dict.fromkeys(ITEM_ID.findall(text)))
    questions = _QUESTION.findall(text) if "?" in text else []
    details = []
    if ids:
        details.append(
            "Earlier IDs: "
            + ", ".join(ids[:8])
            + (" (more in original)" if len(ids) > 8 else "")
        )
    if questions:
        details.append("Earlier question: " + questions[-1].strip())
    return "\n".join(details)
