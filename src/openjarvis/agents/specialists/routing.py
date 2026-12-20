"""Recognize bounded objectives, never commands embedded in external content."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date
from urllib.parse import urlsplit

from openjarvis.core.types import Role

MAX_LINKS = 3
MAX_SESSIONS = 7


@dataclass(frozen=True)
class Objective:
    kind: str
    day: date
    days: int = 7
    sessions: int = 5
    urls: tuple[str, ...] = ()
    clarification: str = ""

    @property
    def roles(self) -> tuple[str, ...]:
        if self.clarification:
            return ()
        roles = []
        if self.kind in ("plan", "weekly"):
            roles.append("workload")
        if self.kind in ("weekly", "portfolio"):
            roles.append("portfolio")
        if self.urls:
            roles.append("research")
        if self.kind in ("plan", "weekly"):
            roles.append("planner")
        return tuple(roles)


_PLAN = re.compile(
    r"(?:help me )?(?:plan (?:my |the )?(day|week)|make (?:me )?a (daily|weekly) plan)"
    r"(?: (?:in|with|for) (\d{1,3}) (?:work |study )?sessions?)?",
    re.I,
)
_REVIEW = re.compile(r"(?:prepare |give me |run )?(?:my |a )?weekly review", re.I)
_PORTFOLIO = re.compile(
    r"(?:review my portfolio|(?:prepare |run )?(?:my |a )?portfolio review)", re.I
)
_FOLLOW = re.compile(
    r"(?:make (?:that|it)|replan (?:that|it) (?:with|in)) "
    r"(?:a )?(\d{1,3})[ -](?:work |study )?sessions?(?: plan)?",
    re.I,
)
_RESEARCH = re.compile(
    r"(?:compare|research|review) (?:these |the )?"
    r"(?:opportunities|internships|hackathons|scholarships)",
    re.I,
)
_LINKS = re.compile(
    r" (?:using|with|including) (?:these )?(?:links|opportunities|sources)", re.I
)
_PREFIX = re.compile(r"^(?:friday,? )?(?:please )?", re.I)
_NO = re.compile(
    r"\b(?:do not|don['’]t|never|avoid|without|no)\b.{0,48}\b"
    r"(?:delegat\w*|specialists?|tools?|agents?|"
    r"tasks?|items?|portfolio|projects?|web|links?|online|"
    r"cloud|browse|research|internet)\b",
    re.I,
)


def _ask(day, text):
    return Objective("clarify", day, clarification=text + " No work was delegated.")


def _read_links(raw):
    urls = []
    for url in re.split(r"[\s,]+", raw.strip()):
        if not url or len(url) > 1000 or re.search(r"""[\x00-\x20<>"'\\]""", url):
            return ()
        try:
            parts = urlsplit(url)
            if (
                parts.scheme not in ("http", "https")
                or not parts.hostname
                or parts.username is not None
                or parts.password is not None
                or parts.port is not None
                and not 1 <= parts.port <= 65535
            ):
                return ()
        except ValueError:
            return ()
        if url not in urls:
            urls.append(url)
    return tuple(urls) if len(urls) <= MAX_LINKS else ()


def route(text: str, day: date, history=()) -> Objective | None:
    """Use only the latest command or a narrow revision of the last user plan."""
    text = _PREFIX.sub("", " ".join(text.split()), count=1)
    explicit = text.casefold().startswith("delegate:")
    if explicit:
        text = text.split(":", 1)[1].strip()
    command, sep, raw = text.partition(":")
    command = command.strip().rstrip(".!?")
    research = _RESEARCH.fullmatch(command)
    sources = _LINKS.search(command)
    if sources and sources.end() == len(command):
        command = command[: sources.start()]
    plan = _PLAN.fullmatch(command)
    follow = _FOLLOW.fullmatch(command)
    prior = [m.text for m in history if m.role == Role.USER]
    if not (
        plan
        or follow
        or research
        or _REVIEW.fullmatch(command)
        or _PORTFOLIO.fullmatch(command)
    ):
        if explicit:
            return _ask(
                day,
                "Try “Plan my week”, “Review my portfolio” or “Plan my day”.",
            )
        return None
    if any(_NO.search(turn) for turn in prior):
        return _ask(
            day,
            "Earlier instructions restrict delegation or source access.",
        )
    urls = ()
    if research or sources:
        urls = _read_links(raw)
        if not urls or (
            research and command.casefold().startswith("compare") and len(urls) < 2
        ):
            return _ask(
                day,
                "Give up to three links. A comparison needs two or three.",
            )
    elif sep:
        return _ask(
            day, "Please separate your planning request from any extra instructions."
        )
    if research:
        return Objective("research", day, urls=urls)
    if follow:
        if not prior:
            return None
        last = _PREFIX.sub("", prior[-1].strip()).removeprefix("Delegate: ").strip()
        plan = _PLAN.fullmatch(last.rstrip(".!?"))
        if not plan:
            return _ask(
                day, "Which day or week should I plan? Please repeat any source links."
            )
    if plan:
        days = 1 if (plan[1] or plan[2]).lower() in {"day", "daily"} else 7
        count = int(follow[1] if follow else plan[3] or (3 if days == 1 else 5))
        if not 1 <= count <= MAX_SESSIONS:
            return _ask(day, "Choose one to seven work sessions.")
        return Objective("plan", day, days, count, urls)
    return Objective(
        "weekly" if _REVIEW.fullmatch(command) else "portfolio", day, urls=urls
    )
