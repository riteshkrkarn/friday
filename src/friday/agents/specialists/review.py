"""Display data for verified, read-only reviews. Never derived from model prose."""

from __future__ import annotations

from datetime import date, timedelta
from typing import TYPE_CHECKING, Literal

from pydantic import BaseModel, Field

if TYPE_CHECKING:
    from .planning import Proposal
    from .routing import Objective
    from .sources import Record


class ReviewItem(BaseModel):
    id: str = Field(pattern="^[a-f0-9]{12}$")
    title: str
    due: date | None
    status: Literal["open", "in_progress", "done"]
    day: date | None = None
    omitted: Literal["earlier", "capacity", "unavailable", "selection"] | None = None


class ReviewView(BaseModel):
    kind: Literal["plan", "weekly", "portfolio"]
    start: date
    end: date
    limit: int = Field(ge=0, le=7)
    window: str
    daily_caps: dict[date, int]
    sessions: list[ReviewItem]
    omitted: list[ReviewItem]
    portfolio: list[ReviewItem]
    projects_only: bool
    can_save: bool = False
    revision: bool = False


def review_view(
    plan: Objective,
    work: tuple[Record, ...],
    portfolio: tuple[Record, ...],
    proposal: Proposal | None,
) -> ReviewView | None:
    """Build the same ordered projection for JSON and streaming chat."""
    if plan.urls or (proposal is None and plan.kind != "portfolio"):
        return None

    def item(row, **extra):
        return ReviewItem(
            id=row.id, title=row.title, due=row.due, status=row.status, **extra
        )

    rows = {row.id: row for row in work}
    sessions = (
        [item(rows[s.record_id], day=s.day) for s in proposal.sessions]
        if proposal
        else []
    )
    included = {s.id for s in sessions}
    omitted = []
    for row in work:
        if row.id in included:
            continue
        if (
            plan.reference_day
            and plan.day > plan.reference_day
            and row.due
            and row.due < plan.day
        ):
            reason = "earlier"
        elif plan.selected_ids and row.id not in plan.selected_ids:
            reason = "selection"
        elif (
            not plan.sessions
            or len(sessions) < plan.sessions
            or (row.due and any(s.day > max(row.due, plan.day) for s in sessions))
        ):
            reason = "unavailable"
        else:
            reason = "capacity"
        omitted.append(item(row, omitted=reason))
    return ReviewView(
        kind=plan.kind,
        start=plan.day,
        end=plan.day + timedelta(days=plan.days - 1),
        limit=plan.sessions if proposal else 0,
        window=plan.window,
        daily_caps={
            plan.day + timedelta(days=i): cap
            for i, cap in enumerate(plan.daily_limits)
            if cap < plan.sessions
        },
        sessions=sessions,
        omitted=omitted,
        portfolio=[item(row) for row in portfolio],
        projects_only=plan.projects_only,
    )
