"""Recognize bounded objectives, never commands embedded in external content."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date
from urllib.parse import urlsplit

from openjarvis.core.types import Role

from .availability import constrain, split_request
from .language import interpret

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
    window: str = ""
    projects_only: bool = False
    daily_limits: tuple[int, ...] = ()
    explicit_sessions: bool = False
    reference_day: date | None = None
    selected_ids: tuple[str, ...] = ()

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


def restricted(text: str) -> bool:
    return bool(_NO.search(text))


def _ask(day, text):
    return Objective("clarify", day, clarification=text + " No work was delegated.")


def _read_links(raw):
    urls = []
    for url in re.split(r",?\s+", raw.strip()):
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


def route(
    text: str, day: date, history=(), *, saved=(), inferred=None
) -> Objective | None:
    """Only the user's own turns may set the objective or availability."""
    result, inline = propose(text, day, history)
    if result and "planner" in result.roles:
        prior = [m.text for m in history if m.role == Role.USER]
        return constrain(result, [*prior, text], saved, inline, inferred=inferred)
    return result


def propose(text: str, day: date, history=()):
    """Separate the request from availability so a correction can replace a limit."""
    result = _objective(text, day, history)
    inline = None
    if result is None:
        request, inline = split_request(text.strip())
        if inline:
            candidate = _objective(request, day, history)
            if candidate and "planner" in candidate.roles:
                result = candidate
    return result, inline


def _objective(text, day, history):
    text = _PREFIX.sub("", " ".join(text.split()), count=1)
    explicit = text.casefold().startswith("delegate:")
    if explicit:
        text = text.split(":", 1)[1].strip()
    command, sep, raw = text.partition(":")
    command = command.strip().rstrip(".!?")
    sources = _LINKS.search(command)
    if sources and sources.end() == len(command):
        command = command[: sources.start()]
    request = interpret(command)
    command = request.command
    research = _RESEARCH.fullmatch(command)
    plan = _PLAN.fullmatch(command)
    follow = _FOLLOW.fullmatch(command)
    reuse = re.fullmatch(r"(.+) using the same links", command, re.I)
    if reuse:
        follow = _FOLLOW.fullmatch(reuse[1])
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
    if any(restricted(turn) for turn in prior):
        return _ask(
            day,
            "Earlier instructions restrict delegation or source access.",
        )
    urls = ()
    if reuse and sources:
        return _ask(day, "Please choose either the same links or new links.")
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
        # Follow only a contiguous chain of user-authored revisions. A quote
        # from the assistant cannot supply a new endpoint or grant access.
        for turn in reversed(prior[-8:]):
            last = _PREFIX.sub("", " ".join(turn.split()), count=1)
            last = re.sub(r"^delegate:\s*", "", last, flags=re.I)
            revision = re.sub(
                r" using the same links$", "", last.rstrip(".!?"), flags=re.I
            )
            if _FOLLOW.fullmatch(interpret(revision).command):
                continue
            original = route(last, day) if not _FOLLOW.match(last) else None
            if original and original.kind in ("plan", "weekly"):
                count = int(follow[1])
                if not 1 <= count <= MAX_SESSIONS:
                    return _ask(day, "Choose one to seven work sessions.")
                if reuse and not original.urls:
                    return _ask(day, "Please supply the links to check.")
                if original.urls and not reuse and not urls:
                    return _ask(
                        day,
                        "Should I use the same links? Repeat the "
                        "request with “using the same links” to confirm.",
                    )
                return Objective(
                    original.kind,
                    day,
                    original.days,
                    count,
                    original.urls if reuse else urls,
                    window=original.window,
                    explicit_sessions=True,
                )
            break
        return _ask(day, "Which day or week should I plan?")
    if plan:
        days = 1 if (plan[1] or plan[2]).lower() in {"day", "daily"} else 7
        count = int(plan[3] or (3 if days == 1 else 5))
        if not 1 <= count <= MAX_SESSIONS:
            return _ask(day, "Choose one to seven work sessions.")
        return Objective(
            "plan",
            day,
            days,
            count,
            urls,
            window=request.window,
            explicit_sessions=bool(plan[3]),
        )
    return Objective(
        "weekly" if _REVIEW.fullmatch(command) else "portfolio",
        day,
        urls=urls,
        projects_only=request.projects_only,
    )
