"""Reconstruct working state from one conversation, without a shared chat cache."""

from __future__ import annotations

import re
from dataclasses import dataclass

from openjarvis.core.types import Message, Role

ITEM_ID = re.compile(r"(?<![a-zA-Z0-9])[a-f0-9]{12}(?![a-zA-Z0-9])", re.I)
_DIRECTIVE = re.compile(
    r"\b(?:never|avoid|except|unless|only|must|don't|do not|without|deadline|due|"
    r"prefer|instead|correction|actually|rather than|leave|keep|always|remember)\b", re.I,
)
_GOAL = re.compile(
    r"^\s*(?:please\s+)?(?:i (?:need|want|plan) to|our goal|goal|new topic|"
    r"help me|plan|compare|find|research|prepare|summari[sz]e|review|create|write|organize)\b", re.I,
)
_RESET = re.compile(r"^\s*(?:new topic|start over|forget that|change of plans)\b", re.I)
_QUESTION = re.compile(r"[^.!?\n]{1,240}\?")


@dataclass(frozen=True)
class WorkingContext:
    """Message numbers use the same user/assistant numbering as conversation_history."""

    objective: int | None
    constraints: tuple[int, ...]
    candidates: tuple[str, ...]
    question: str
    last_answer: int

    @classmethod
    def from_turns(cls, turns: list[Message]) -> WorkingContext:
        objective = None
        constraints = []
        candidates: tuple[str, ...] = ()
        question = ""
        last_answer = 0
        position = 0
        for turn in turns:
            if turn.role not in (Role.USER, Role.ASSISTANT):
                continue
            position += 1
            body = turn.text
            if turn.role == Role.USER:
                if _RESET.search(body):
                    candidates, question, objective = (), "", None
                    constraints.clear()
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
        return cls(objective, tuple(constraints), candidates, question, last_answer)

    def index_note(self) -> str:
        """Only emit pointers, never user or retrieved text in the system role."""
        if not self.objective:
            return ""
        refs = ", ".join(map(str, self.constraints[-8:])) or "none identified"
        open_question = f" Answer {self.last_answer} asked a question." if self.question else ""
        return (
            f"\n\nEarlier conversation (user and assistant turns only, numbered from 1): "
            f"goal in turn {self.objective}, constraints or corrections in turns {refs}."
            f"{open_question} Check these sources when relevant. The latest request takes "
            "precedence. After each tool, check prerequisites and report unresolved steps."
        )


def retained_answer_details(text: str) -> str:
    """Keep IDs and the last question from the omitted part in the same role."""
    ids = list(dict.fromkeys(ITEM_ID.findall(text)))
    questions = _QUESTION.findall(text) if "?" in text else []
    details = []
    if ids:
        details.append("Earlier IDs: " + ", ".join(ids[:8]) + (" (more in original)" if len(ids) > 8 else ""))
    if questions:
        details.append("Earlier question: " + questions[-1].strip())
    return "\n".join(details)
