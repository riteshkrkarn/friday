"""Morning brief and report preference routes."""

from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

from openjarvis.reports.morning_brief import (
    BriefPreferencesStore,
    generate_morning_brief,
)
from openjarvis.server.friday_stores import open_store
from openjarvis.tools.item_store import IdempotencyConflict, ItemStore

router = APIRouter(prefix="/v1/brief", tags=["brief"])


class UpdateBriefPreferencesRequest(BaseModel):
    include: Optional[str] = None
    exclude: Optional[str] = None
    instruction: Optional[str] = None
    version: Optional[str] = None


_open_item_store = ItemStore


_open_prefs_store = BriefPreferencesStore


@router.get("")
async def get_morning_brief(request: Request):
    """Generate today's personalized morning brief using saved items & preferences."""
    with (
        open_store(request, _open_item_store) as store,
        open_store(request, _open_prefs_store) as prefs_store,
    ):
        brief = generate_morning_brief(store, prefs_store)
        return {
            "date": brief.date,
            "text": brief.text,
            "synthesized_by": brief.synthesized_by,
            "sections": {
                k: [i.to_dict() for i in v] for k, v in brief.sections.items()
            },
            "preferences": brief.preferences.to_dict(),
        }


@router.get("/preferences")
async def get_brief_preferences(request: Request):
    """Get remembered morning brief include/exclude preferences."""
    with open_store(request, _open_prefs_store) as prefs_store:
        return prefs_store.get_preferences().to_dict()


@router.post("/preferences")
async def update_brief_preferences(
    request: Request, body: UpdateBriefPreferencesRequest
):
    """Update and persist morning brief include/exclude preferences."""
    try:
        with open_store(request, _open_prefs_store) as prefs_store:
            return prefs_store.update(**body.model_dump()).to_dict()
    except IdempotencyConflict as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
