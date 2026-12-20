"""Item routes — CRUD and search endpoints for Friday personal items."""

from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Header, HTTPException, Query, Request
from pydantic import BaseModel, Field

from openjarvis.server.friday_stores import open_store
from openjarvis.tools.item_store import (
    IdempotencyConflict,
    IdempotencyResultGone,
    ItemStore,
)

router = APIRouter(prefix="/v1/items", tags=["items"])


class CreateItemRequest(BaseModel):
    title: str = Field(..., min_length=1)
    item_type: str = Field(..., description="hackathon, project, task, or achievement")
    due_date: Optional[str] = None
    status: str = "open"
    needs_update: Optional[bool] = None
    notes: str = ""


class UpdateItemRequest(BaseModel):
    title: Optional[str] = None
    item_type: Optional[str] = None
    due_date: Optional[str] = None
    status: Optional[str] = None
    needs_update: Optional[bool] = None
    notes: Optional[str] = None


class CaptureTextRequest(BaseModel):
    text: str = Field(..., min_length=1)


_open_store = ItemStore


@router.get("")
async def list_items(
    request: Request,
    item_type: Optional[str] = Query(default=None),
    status: Optional[str] = Query(default=None),
    due_before: Optional[str] = Query(default=None),
    due_after: Optional[str] = Query(default=None),
    needs_update: Optional[bool] = Query(default=None),
    q: Optional[str] = Query(default=None),
    limit: int = Query(default=100, ge=1, le=1000),
    today_view: bool = Query(default=False),
):
    """Today excludes archived items and prioritizes active work before the limit."""
    try:
        with open_store(request, _open_store) as store:
            items = store.list_items(
                item_type=item_type,
                status=status,
                due_before=due_before,
                due_after=due_after,
                needs_update=needs_update,
                query=q,
                limit=limit,
                today_view=today_view,
            )
            return {"items": [i.to_dict() for i in items], "count": len(items)}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("", status_code=201)
async def create_item(
    request: Request,
    body: CreateItemRequest, idempotency_key: Optional[str] = Header(default=None)
):
    """Create a new personal item."""
    try:
        with open_store(request, _open_store) as store:
            item = store.add_item(
                title=body.title,
                item_type=body.item_type,
                due_date=body.due_date,
                status=body.status,
                needs_update=body.needs_update,
                notes=body.notes,
                idempotency_key=idempotency_key,
            )
            return item.to_dict()
    except IdempotencyConflict as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except IdempotencyResultGone as exc:
        raise HTTPException(status_code=410, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/upcoming")
async def upcoming_items(request: Request, within_days: int = Query(default=7, ge=0, le=365)):
    """Return open/in-progress items with deadlines in the next N days."""
    with open_store(request, _open_store) as store:
        items = store.upcoming_deadlines(within_days=within_days)
        return {"items": [i.to_dict() for i in items], "count": len(items)}


@router.get("/pending-updates")
async def pending_update_items(request: Request):
    """Return items flagged as needing a resume or portfolio update."""
    with open_store(request, _open_store) as store:
        items = store.pending_updates()
        return {"items": [i.to_dict() for i in items], "count": len(items)}


@router.get("/{item_id}")
async def get_item(request: Request, item_id: str):
    """Fetch a single item by ID."""
    with open_store(request, _open_store) as store:
        item = store.get_item(item_id)
        if item is None:
            raise HTTPException(status_code=404, detail=f"Item {item_id!r} not found")
        return item.to_dict()


@router.patch("/{item_id}")
async def update_item(
    request: Request,
    item_id: str, body: UpdateItemRequest,
    idempotency_key: Optional[str] = Header(default=None),
    if_match: Optional[str] = Header(default=None),
):
    """Update fields on an existing item."""
    updates = body.model_dump(exclude_unset=True)
    if not updates or any(v is None for k, v in updates.items() if k != "due_date"):
        raise HTTPException(400, "Specify valid fields to change")
    try:
        with open_store(request, _open_store) as store:
            item = store.change_once(
                item_id, updates, key=idempotency_key,
                version=if_match.strip('"') if if_match is not None else None,
            )
            if item is None:
                raise HTTPException(status_code=404, detail=f"Item {item_id!r} not found")
            return item.to_dict()
    except IdempotencyConflict as exc:
        raise HTTPException(409, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.delete("/{item_id}")
async def delete_item(
    request: Request,
    item_id: str, idempotency_key: Optional[str] = Header(default=None),
    if_match: Optional[str] = Header(default=None),
):
    """Delete an item by ID."""
    try:
        with open_store(request, _open_store) as store:
            if not store.change_once(
                item_id, None, key=idempotency_key,
                version=if_match.strip('"') if if_match is not None else None,
            ):
                raise HTTPException(404, f"Item {item_id!r} not found")
            return {"deleted": item_id}
    except IdempotencyConflict as exc:
        raise HTTPException(409, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc


@router.post("/capture", status_code=201)
async def capture_item_text(
    body: CaptureTextRequest, request: Request, idempotency_key: Optional[str] = Header(default=None)
):
    """Extract structured fields from natural-language text and save to ItemStore."""
    from openjarvis.capture.quick_capture import capture_text

    try:
        with open_store(request, _open_store) as store:
            res = capture_text(
                body.text,
                store=store,
                engine=getattr(request.app.state, "engine", None),
                model=getattr(request.app.state, "model", None),
                idempotency_key=idempotency_key,
            )
            return {
                "item": res.item.to_dict(),
                "raw_text": res.raw_text,
                "extractor_used": res.extractor_used,
            }
    except IdempotencyConflict as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except IdempotencyResultGone as exc:
        raise HTTPException(status_code=410, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
