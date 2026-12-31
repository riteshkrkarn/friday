"""Hackathon discovery for the active Friday profile."""

from typing import Annotated

from fastapi import APIRouter, HTTPException, Path, Query, Request, Response

from friday.hackathons.catalog import Catalog
from friday.hackathons.discovery import refresh
from friday.hackathons.models import EventAction, Match, Profile, Source
from friday.server.friday_stores import open_store
from friday.tools.item_store import IdempotencyConflict

router = APIRouter(prefix="/v1/hackathons", tags=["hackathons"])
ProfileName = Annotated[str, Path(max_length=80, pattern=r"^\w[\w .-]*$")]


@router.get("")
def browse(
    request: Request,
    source: Source | None = None,
    match: Match | None = None,
    q: str = Query("", max_length=100),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    include_ignored: bool = False,
):
    """Read the local catalog, with current profile matches and source freshness."""
    with open_store(request, Catalog) as catalog:
        return catalog.browse(
            source=source,
            match=match,
            q=q,
            limit=limit,
            offset=offset,
            include_ignored=include_ignored,
        )


@router.post("/actions")
def apply_action(request: Request, body: EventAction):
    """Track a listing in Today or change its visibility in discovery."""
    with open_store(request, Catalog) as catalog:
        try:
            item = catalog.apply_action(body)
        except IdempotencyConflict as exc:
            raise HTTPException(409, str(exc)) from exc
        return {"action": body.action, "item": item.to_dict() if item else None}


@router.post("/refresh")
def refresh_catalog(request: Request, response: Response):
    """Refresh both public sources. Failed sources retain their previous snapshots."""
    with open_store(request, Catalog) as catalog:
        report = refresh(catalog)
    if report["status"] == "failed":
        response.status_code = 502
    return report


@router.get("/profiles")
def profiles(request: Request) -> dict[str, Profile]:
    with open_store(request, Catalog) as catalog:
        return catalog.profiles()


@router.put("/profiles/{name}")
def save_profile(request: Request, name: ProfileName, profile: Profile) -> Profile:
    with open_store(request, Catalog) as catalog:
        catalog.save_profile(name, profile)
    return profile


@router.delete("/profiles/{name}", status_code=204)
def delete_profile(request: Request, name: ProfileName):
    with open_store(request, Catalog) as catalog:
        if not catalog.delete_profile(name):
            raise HTTPException(404, "Unknown hackathon profile")
