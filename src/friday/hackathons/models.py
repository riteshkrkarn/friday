"""Normalized source records and local discovery preferences."""

from __future__ import annotations

import re
from datetime import date
from typing import Annotated, Literal
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    HttpUrl,
    StringConstraints,
)

Source = Literal["devpost", "devfolio"]
Mode = Literal["remote", "in_person", "hybrid"]
Match = Literal["matched", "possible", "other", "unfiltered"]
Term = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)
]


class Listing(BaseModel):
    source: Source
    external_id: Term
    title: str = Field(min_length=1)
    url: HttpUrl
    states: list[str]
    mode: Mode | None = None
    location: str | None = None
    topics: list[str] = Field(default_factory=list)
    summary: str = ""
    timezone: str | None = None
    starts_at: AwareDatetime | None = None
    ends_at: AwareDatetime | None = None
    registration_starts_at: AwareDatetime | None = None
    registration_ends_at: AwareDatetime | None = None
    # Devpost's public feed supplies calendar dates, not midnight instants.
    submission_start: date | None = None
    submission_deadline: date | None = None

    @property
    def canonical_url(self) -> str:
        url = urlsplit(str(self.url))
        params = [
            (key, value)
            for key, value in parse_qsl(url.query, keep_blank_values=True)
            if not key.lower().startswith("utm_")
            and key.lower() not in {"gclid", "fbclid"}
        ]
        return urlunsplit(
            (url.scheme, url.netloc, url.path.rstrip("/"), urlencode(params), "")
        )


class Profile(BaseModel):
    model_config = ConfigDict(extra="forbid")
    enabled: bool = True
    modes: list[Mode] = Field(default_factory=list, max_length=3)
    locations: list[Term] = Field(default_factory=list, max_length=20)
    topics: list[Term] = Field(default_factory=list, max_length=20)
    keywords: list[Term] = Field(default_factory=list, max_length=20)

    @property
    def active(self) -> bool:
        return self.enabled and any(
            (self.modes, self.locations, self.topics, self.keywords)
        )


class EventAction(BaseModel):
    model_config = ConfigDict(extra="forbid")
    event_id: str = Field(min_length=1, max_length=128)
    revision: str = Field(min_length=1, max_length=64)
    action: Literal["interested", "joined", "ignore", "restore"]
    due_date: date | None = None
    # Explicit selection for linking a previously captured hackathon.
    item_id: str | None = None
    item_version: str | None = None


class MatchResult(BaseModel):
    match: Match
    profile: str | None = None
    reasons: list[str] = Field(default_factory=list)
    missing: list[str] = Field(default_factory=list)


def _topic(value: str) -> str:
    key = value.casefold().strip()
    return "ai" if key in {"machine learning/ai", "artificial intelligence"} else key


def _contains(text: str, term: str) -> bool:
    return bool(re.search(r"(?<!\w)" + re.escape(term) + r"(?!\w)", text, re.I))


def match_event(listings: list[Listing], profiles: dict[str, Profile]) -> MatchResult:
    """Match any profile, requiring all its specified criteria across the event."""
    modes = {row.mode for row in listings if row.mode}
    locations = [row.location for row in listings if row.location]
    topics = {_topic(tag) for row in listings for tag in row.topics}
    text = "\n".join(f"{row.title}\n{row.summary}" for row in listings)
    best = MatchResult(match="unfiltered")
    for name, profile in profiles.items():
        if not profile.active:
            continue
        if best.match == "unfiltered":
            best = MatchResult(match="other")
        reasons, missing = [], []
        for field, terms, known, check in (
            ("mode", profile.modes, modes, modes.__contains__),
            (
                "location",
                profile.locations,
                locations,
                lambda term: any(_contains(loc, term) for loc in locations),
            ),
            ("topic", profile.topics, topics, lambda term: _topic(term) in topics),
            ("keyword", profile.keywords, text, lambda term: _contains(text, term)),
        ):
            if not terms:
                continue
            if not known:
                missing.append(field)
                continue
            matches = [term for term in terms if check(term)]
            if not matches:
                break
            reasons.append(f"{field}: {', '.join(matches)}")
        else:
            if not missing:
                return MatchResult(match="matched", profile=name, reasons=reasons)
            if best.match == "other" or len(reasons) > len(best.reasons):
                best = MatchResult(
                    match="possible", profile=name, reasons=reasons, missing=missing
                )
    return best
