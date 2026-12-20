"""Repetition tracker and confirmation-gated rule routes."""

from __future__ import annotations

from dataclasses import asdict
from datetime import datetime
from typing import Literal, Optional

from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel, ConfigDict, Field

from openjarvis.learning.assistance import (
    PreferenceConflict,
    preferences,
    update_preferences,
)
from openjarvis.learning.repetition import DEFAULT_REPEAT_THRESHOLD, RepetitionStore
from openjarvis.learning.suggestions import respond, suggestions
from openjarvis.reminders.delivery import scheduled_activity
from openjarvis.server.friday_stores import open_store
from openjarvis.tools.item_store import IdempotencyConflict, ItemStore

router = APIRouter(prefix="/v1/repetitions", tags=["repetitions"])


class TrackRepetitionRequest(BaseModel):
    action_key: str = Field(..., min_length=1)
    label: str = Field(..., min_length=1)
    weekday: Optional[str] = None
    suggested_schedule: str = ""
    threshold: int = DEFAULT_REPEAT_THRESHOLD


class DecideRuleRequest(BaseModel):
    decision: str = Field(..., description="accept, change, or reject")
    version: Optional[str] = None
    updated_prompt: Optional[str] = None
    updated_schedule: Optional[str] = None


_open_store = RepetitionStore


@router.post("/track")
async def track_repetition(request: Request, body: TrackRepetitionRequest):
    """Record a repeated user action and propose a rule once threshold is met."""
    try:
        with open_store(request, _open_store) as store:
            rule = store.record_event(
                body.action_key,
                body.label,
                weekday=body.weekday,
                suggested_schedule=body.suggested_schedule,
                threshold=body.threshold,
            )
            return {
                "recorded": store.recorded,
                "proposed_rule": rule.to_dict() if rule else None,
            }
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/rules")
async def list_learned_rules(
    request: Request, status: Optional[str] = Query(default=None)
):
    """List proposed, accepted, or rejected rules."""
    try:
        with open_store(request, _open_store) as store:
            rules = store.list_rules(status=status)
            return {"rules": [r.to_dict() for r in rules], "count": len(rules)}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/rules/{rule_id}/decide")
async def decide_learned_rule(request: Request, rule_id: str, body: DecideRuleRequest):
    """Accept, change, or reject a proposed rule (required before acting)."""
    try:
        with open_store(request, _open_store) as store:
            version = body.version
            previous = store.get_rule(rule_id)
            if previous and previous.supports_reminder():
                # A legacy caller may only decide an untouched proposal.
                # Compare that original version inside the write transaction.
                if version is None:
                    version = previous.created_at
                if body.updated_prompt is not None:
                    raise ValueError("Only the reminder time and weekday can change")
            rule = store.decide_rule(
                rule_id,
                body.decision,
                updated_prompt=body.updated_prompt,
                version=version,
                updated_schedule=body.updated_schedule,
            )
            if rule is None:
                raise HTTPException(
                    status_code=404, detail=f"Rule {rule_id!r} not found"
                )
            return rule.to_dict()
    except IdempotencyConflict as exc:
        raise HTTPException(409, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


class AssistancePatch(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    version: int
    learning: bool | None = None
    suggestions: bool | None = None
    deadlines: bool | None = None
    portfolio: bool | None = None
    routines: bool | None = None
    pause_reminders: bool | None = None
    quiet_start: str | None = None
    quiet_end: str | None = None
    horizon_days: int | None = None


class SuggestionResponse(BaseModel):
    decision: Literal["dismiss", "snooze"]
    day: str


@router.get("/assistance")
def get_assistance(request: Request, summary: bool = False):
    now = datetime.now().astimezone()
    scheduler = getattr(request.app.state, "friday_reminder_scheduler", None)
    with open_store(request, _open_store) as rules, ItemStore(rules._db_path) as items:
        cards = suggestions(items, rules, now)
        if summary:
            return {"day": now.date().isoformat(), "count": len(cards)}
        settings = preferences(items._conn)
        return {
            "settings": asdict(settings),
            "day": now.date().isoformat(),
            "quiet": settings.quiet(now),
            "scheduler_running": bool(scheduler and scheduler.is_running),
            "suggestions": [asdict(s) for s in cards],
            "activity": scheduled_activity(items._conn),
        }


@router.patch("/assistance")
def patch_assistance(request: Request, body: AssistancePatch):
    with open_store(request, _open_store) as store:
        try:
            return asdict(
                update_preferences(store._conn, **body.model_dump(exclude_unset=True))
            )
        except PreferenceConflict as exc:
            raise HTTPException(409, str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc


@router.post("/suggestions/{signal_id}/respond")
def respond_to_suggestion(request: Request, signal_id: str, body: SuggestionResponse):
    with open_store(request, _open_store) as rules, ItemStore(rules._db_path) as items:
        try:
            until = respond(
                items,
                rules,
                datetime.now().astimezone(),
                signal_id,
                body.decision,
                body.day,
            )
            return {"id": signal_id, "decision": body.decision, "until": until}
        except PreferenceConflict as exc:
            raise HTTPException(409, str(exc)) from exc
