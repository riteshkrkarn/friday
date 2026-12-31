"""Fetch independent feeds in parallel, then publish each snapshot atomically."""

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone

import httpx

from friday.hackathons.catalog import Catalog
from friday.hackathons.models import Listing
from friday.hackathons.sources import FEEDS, FeedError


def _fetch(source: str, client: httpx.Client) -> tuple[list[Listing], str | None]:
    try:
        rows = FEEDS[source](client)
        if not rows:
            return [], "No usable listings returned"
        return rows, None
    except FeedError as exc:
        return [], str(exc)
    except httpx.HTTPStatusError as exc:
        return [], f"HTTP {exc.response.status_code}"
    except httpx.HTTPError as exc:
        return [], type(exc).__name__
    except (ValueError, KeyError, TypeError, AttributeError):
        # Do not expose response bodies, including unrelated participant data.
        return [], "Unexpected feed format"


def refresh(catalog: Catalog, *, transport: httpx.BaseTransport | None = None) -> dict:
    started = datetime.now(timezone.utc).isoformat(timespec="microseconds")
    with (
        httpx.Client(
            headers={
                "User-Agent": "Friday/1.0 (hackathon discovery)",
                "Accept": "application/json",
            },
            timeout=12,
            transport=transport,
        ) as client,
        ThreadPoolExecutor(max_workers=len(FEEDS)) as pool,
    ):
        jobs = {name: pool.submit(_fetch, name, client) for name in FEEDS}
        for source, job in jobs.items():
            rows, error = job.result()
            catalog.record_refresh(source, started, rows, error)
    sources = catalog.sources()
    failed = sum(bool(info["error"]) for info in sources.values())
    status = "failed" if failed == len(sources) else "partial" if failed else "ok"
    return {"status": status, "sources": sources}
