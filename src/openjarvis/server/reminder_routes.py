"""Reminder routes — preview, trigger, and Web UI notification endpoints."""

from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Header, HTTPException, Query, Request
from pydantic import BaseModel, Field

from openjarvis.reminders.delivery import DeliveryConflict, deliver_once, receipt
from openjarvis.reminders.service import (
    DEFAULT_REMINDER_EMAIL,
    WebNotificationStore,
    build_reminder_digest,
    run_daily_reminders,
)
from openjarvis.server.friday_stores import open_store
from openjarvis.tools.item_store import ItemStore

router = APIRouter(prefix="/v1/reminders", tags=["reminders"])


class RunRemindersRequest(BaseModel):
    within_days: int = Field(2, ge=0, le=365)
    email_to: str = DEFAULT_REMINDER_EMAIL
    telegram_chat_id: str = ""


_open_item_store = ItemStore


_open_web_store = WebNotificationStore


@router.get("/preview")
async def preview_reminders(
    request: Request, within_days: int = Query(default=2, ge=0, le=365)
):
    """Preview upcoming/overdue deadlines and pending resume/portfolio updates."""
    with open_store(request, _open_item_store) as store:
        digest = build_reminder_digest(store, within_days=within_days)
        return {
            "has_items": digest.has_items,
            "subject": digest.subject,
            "body": digest.body,
            "overdue": [i.to_dict() for i in digest.overdue],
            "upcoming": [i.to_dict() for i in digest.upcoming],
            "pending_updates": [i.to_dict() for i in digest.pending_updates],
        }


@router.post("/run")
def trigger_reminders(
    request: Request,
    body: Optional[RunRemindersRequest] = None,
    idempotency_key: Optional[str] = Header(default=None),
):
    """Run a digest once per supplied operation ID across all delivery channels."""
    req = body or RunRemindersRequest()
    with (
        open_store(request, _open_item_store) as store,
        open_store(request, _open_web_store) as web_store,
    ):

        def send():
            digest, report = run_daily_reminders(
                store=store,
                web_store=web_store,
                **req.model_dump(),
            )
            return {
                "has_items": digest.has_items,
                "subject": digest.subject,
                **receipt(report),
            }

        if idempotency_key is None:
            return send()
        if not 1 <= len(idempotency_key.strip()) <= 256:
            raise HTTPException(400, "Invalid delivery key")
        try:
            return deliver_once(
                web_store._db_path,
                "api:" + idempotency_key.strip(),
                req.model_dump(),
                send,
            )
        except DeliveryConflict as exc:
            raise HTTPException(409, str(exc)) from exc


@router.get("/notifications")
async def list_notifications(
    request: Request,
    unread_only: bool = Query(default=True),
    limit: int = Query(default=50, ge=1, le=500),
):
    """List Web UI reminder notifications."""
    with open_store(request, _open_web_store) as web_store:
        items = web_store.list_notifications(unread_only=unread_only, limit=limit)
        return {"notifications": items, "count": len(items)}


@router.post("/notifications/{notif_id}/read")
async def mark_notification_read(request: Request, notif_id: str):
    """Mark a Web UI reminder notification as read."""
    with open_store(request, _open_web_store) as web_store:
        if not web_store.mark_read(notif_id):
            raise HTTPException(
                status_code=404, detail=f"Notification {notif_id!r} not found"
            )
        return {"id": notif_id, "is_read": True}
