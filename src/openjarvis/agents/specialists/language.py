"""Normalize complete, read-only requests. Never extract commands from prose."""

from __future__ import annotations

import re
from dataclasses import dataclass

_WORDS = "zero one two three four five six seven eight nine ten eleven twelve".split()
NUMBER = r"(?:\d{1,3}|" + "|".join(_WORDS) + r")"


def number(text: str) -> int:
    return int(text) if text.isdecimal() else _WORDS.index(text.lower())


_POLITE = re.compile(r"^(?:(?:can|could|would) you (?:please )?|please )")
_PRIORITY = re.compile(
    r"(?:what (?:should|can|do) i |(?:help me )?(?:decide|figure out) what to )"
    r"(?:work on|focus on|prioriti[sz]e|tackle|do)(?: first)?"
    r"(?: (today|this week|tonight))?"
)
_WINDOW = re.compile(
    r"\b(?:after|before) (?:my )?(?:classes|class|work|internship|shift)\b"
)
_WEEK = re.compile(
    r"(?:(?:review|go over|recap|walk me through|summari[sz]e) (?:my|this) week"
    r"(?: and (?:tell|show) me what i (?:missed|still need to do))?"
    r"|what (?:did i miss|have i missed) this week)"
)
_PROJECTS = re.compile(
    r"(?:which|what) (?:of )?(?:my )?(?:(?:completed|finished) )?projects "
    r"(?:should|can|could) i (?:put on|add to|include (?:in|on)|highlight (?:in|on)) "
    r"(?:my )?(?:r[eé]sum[eé]|cv|portfolio)"
)
_FREE = re.compile(
    rf"i(?: have|'ve got|'ve| have got) (?:only )?({NUMBER}) "
    r"(?:free |available )?(evening|morning|afternoon)s?(?: free| available)?"
    r"(?: this week)?[.,!?] (.+)"
)
_FIT = re.compile(
    r"(?:help me )?(?:plan|schedule|organi[sz]e|fit|balance) (?:my )?"
    r"(?:(?:internship|college|school|study|project) (?:and (?:my )?)?){0,2}"
    r"(?:work|coursework|studies|tasks|week|assignments)"
    r"(?: (?:around|into|in|across) (?:those|them|that time))?"
)


@dataclass(frozen=True)
class Request:
    command: str
    window: str = ""
    projects_only: bool = False


def interpret(text: str) -> Request:
    """Map phrasing to existing objectives without adding tools or URLs."""
    command = _POLITE.sub("", text.lower().replace("’", "'"), count=1)
    if _WEEK.fullmatch(command):
        return Request("weekly review")
    if _PROJECTS.fullmatch(command):
        return Request("review my portfolio", projects_only=True)
    if re.fullmatch(r"(?:help me )?(?:improve|check|go over) my portfolio", command):
        return Request("review my portfolio")
    if free := _FREE.fullmatch(command):
        if _FIT.fullmatch(_POLITE.sub("", free[3], count=1)):
            return Request(f"plan my week in {number(free[1])} sessions", free[2])
    window = ""
    # Only take a modifier from an edge of a priority question.
    match = _WINDOW.search(command)
    if match and (match.end() == len(command) or command[match.end() :] == " today"):
        window = match[0]
        command = " ".join((command[: match.start()] + command[match.end() :]).split())
    if priority := _PRIORITY.fullmatch(command):
        when = priority[1]
        if when or window:
            return Request(
                "plan my week" if when == "this week" else "plan my day",
                window or ("evening" if when == "tonight" else ""),
            )
    if window and not re.fullmatch(r"(?:help me )?plan (?:my |the )?day", command):
        return Request(text)
    command = re.sub(
        rf"\b({NUMBER})(?=[ -](?:(?:work|study) )?sessions?\b)",
        lambda m: str(number(m[1])),
        command,
    )
    return Request(command, window)
