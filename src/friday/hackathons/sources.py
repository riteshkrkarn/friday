"""Public JSON feeds only. No profile or personal item data leaves Friday."""

from __future__ import annotations

import re
from datetime import date
from typing import Any

import httpx

from friday.hackathons.models import Listing

DEVPOST = "https://devpost.com/api/hackathons"
DEVFOLIO = "https://api.devfolio.co/api/hackathons"
_MAX_PAGES = 12
_MONTHS = "jan feb mar apr may jun jul aug sep oct nov dec".split()


class FeedError(Exception):
    """A feed did not supply a complete, usable snapshot."""


def _page(client: httpx.Client, url: str, **params: Any) -> dict:
    response = client.get(url, params=params)
    response.raise_for_status()
    data = response.json()
    if not isinstance(data, dict):
        raise FeedError("Expected a JSON object")
    return data


def submission_period(period: str) -> tuple[date | None, date | None]:
    """Devpost omits repeated months and years, including on single-day events."""
    match = re.fullmatch(
        r"(?:([a-z]+) (\d{1,2})(?:, (\d{4}))?\s*[-–]\s*)?"
        r"(?:([a-z]+) )?(\d{1,2}), (\d{4})",
        period.strip().lower(),
    )
    if not match:
        return None, None
    start_month, start_day, start_year, end_month, end_day, end_year = match.groups()
    try:
        month = _MONTHS.index((end_month or start_month or "")[:3]) + 1
        end = date(int(end_year), month, int(end_day))
        if not start_month:
            return end, end
        first = _MONTHS.index(start_month[:3]) + 1
        year = int(start_year) if start_year else end.year - (first > month)
        start = date(year, first, int(start_day))
        if start <= end:
            return start, end
    except ValueError:
        pass
    return None, None


def _topics(row: dict) -> list[str]:
    return [
        tag["name"].strip()
        for tag in row.get("themes") or []
        if isinstance(tag, dict)
        and tag.get("name")
        and tag["name"].strip().casefold() != "no restrictions"
    ]


def _devpost_listing(row: dict) -> Listing:
    place = row.get("displayed_location") or {}
    location = place.get("location")
    mode = None
    # Devpost often supplies the venue and format as a single label.
    label = (location or "").strip().casefold()
    if re.search(r"\bhybrid\b", label) or re.search(
        r"(?:[+&/]|\band\b)\s*(?:online|virtual|remote)\b"
        r"|\b(?:online|virtual|remote)\s*(?:[+&/]|\band\b)\s*\w",
        label,
    ):
        mode = "hybrid"
    elif place.get("icon") == "globe" or re.fullmatch(
        r"(?:global\s+)?(?:online|virtual|remote)(?:\s+(?:online|virtual|remote))*",
        label,
    ):
        mode, location = "remote", None
    elif label:
        mode = "in_person"
    start, end = submission_period(row.get("submission_period_dates") or "")
    return Listing(
        source="devpost",
        external_id=str(row.get("id") or ""),
        title=row["title"].strip(),
        url=row["url"],
        states=[row["open_state"]],
        mode=mode,
        location=location,
        topics=_topics(row),
        submission_start=start,
        submission_deadline=end,
    )


def devpost(client: httpx.Client) -> list[Listing]:
    listings = {}
    for page in range(1, _MAX_PAGES + 1):
        data = _page(
            client,
            DEVPOST,
            **{
                "status[]": ["upcoming", "open"],
                "per_page": 40,
                "page": page,
            },
        )
        rows, meta = data["hackathons"], data["meta"]
        total, size = int(meta["total_count"]), int(meta["per_page"])
        if not isinstance(rows, list) or size <= 0 or total < 0:
            raise FeedError("Invalid Devpost page")
        expected = min(size, total - (page - 1) * size)
        if len(rows) < expected or (not rows and total):
            raise FeedError("Incomplete Devpost page")
        for row in rows:
            if row["open_state"] in {"open", "upcoming"}:
                listing = _devpost_listing(row)
                listings[listing.external_id] = listing
        if page * size >= total:
            return list(listings.values())
    raise FeedError("Devpost pagination exceeded the refresh limit")


def _devfolio_listing(row: dict, state: str) -> Listing:
    settings = row.get("hackathon_setting") or {}
    domain = settings.get("subdomain") or row["slug"]
    if not re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", domain, re.I):
        raise FeedError("Invalid Devfolio event subdomain")
    mode = None
    if row.get("is_online") is not None:
        mode = "remote" if row["is_online"] else "in_person"
    return Listing(
        source="devfolio",
        external_id=row.get("uuid") or row["slug"],
        title=row["name"].strip(),
        url=f"https://{domain}.devfolio.co/",
        states=[state],
        mode=mode,
        location=row.get("location")
        or ", ".join(
            part
            for part in (row.get("city"), row.get("state"), row.get("country"))
            if part
        )
        or None,
        topics=_topics(row),
        summary=(row.get("tagline") or row.get("desc") or "")[:500],
        timezone=row.get("timezone"),
        starts_at=row.get("starts_at"),
        ends_at=row.get("ends_at"),
        registration_starts_at=settings.get("reg_starts_at"),
        registration_ends_at=settings.get("reg_ends_at")
        or row.get("application_ends_at"),
    )


def devfolio(client: httpx.Client) -> list[Listing]:
    listings: dict[str, Listing] = {}
    for state in ("application_open", "upcoming", "live"):
        received = 0
        for page in range(1, _MAX_PAGES + 1):
            data = _page(client, DEVFOLIO, filter=state, page=page, limit=20)
            rows, pages = data["result"], int(data["pages"])
            count = int(data["count"])
            if not isinstance(rows, list) or pages < 0 or count < 0:
                raise FeedError("Invalid Devfolio page")
            received += len(rows)
            if (not rows and count) or (page >= pages and received < count):
                raise FeedError("Incomplete Devfolio page")
            for row in rows:
                if row.get("private") or row.get("type", "HACKATHON") != "HACKATHON":
                    continue
                listing = _devfolio_listing(row, state)
                saved = listings.setdefault(listing.external_id, listing)
                if state not in saved.states:
                    saved.states.append(state)
            if page >= pages:
                break
        else:
            raise FeedError("Devfolio pagination exceeded the refresh limit")
    return list(listings.values())


FEEDS = {"devpost": devpost, "devfolio": devfolio}
