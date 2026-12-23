"""Scoped local agents for Today records and a proposed work plan."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from datetime import date, timedelta

from .sources import Read, Record, SourceError


@dataclass(frozen=True)
class Review:
    ids: tuple[str, ...]
    gaps: tuple[str, ...] = ()


@dataclass(frozen=True)
class Session:
    day: date
    record_id: str


@dataclass(frozen=True)
class Proposal:
    sessions: tuple[Session, ...]
    waiting: int
    crowded: tuple[date, ...]


class WorkloadAgent:
    """Separate current and overdue obligations from future work."""

    def run(self, read: Read, day: date, days: int) -> Review:
        end = day + timedelta(days=days)
        gaps = []
        records = {}
        for key in ("open", "in_progress"):
            try:
                source = read(key)
            except SourceError as error:
                gaps.append(f"{key.replace('_',' ')} items — {error}")
                continue
            if source.truncated:
                gaps.append(f"Only the first {len(source.records)} {key} items checked")
            for item in source.records:
                if item.id in records:
                    raise SourceError("Record changed during review")
                if item.due is None or item.due < end:
                    records[item.id] = item

        def priority(item):
            return (item.due or date.max, item.status != "in_progress", item.id)

        return Review(
            tuple(i.id for i in sorted(records.values(), key=priority)), tuple(gaps)
        )


class PortfolioAgent:
    """Identify completed milestones needing evidence for a portfolio."""

    def run(self, read: Read) -> Review:
        source = read("updates")
        rows = [
            item
            for item in source.records
            if item.kind != "task" and item.status == "done"
        ]
        gaps = (
            ("Only the first page of updates was checked",) if source.truncated else ()
        )
        return Review(tuple(item.id for item in rows), gaps)


class PlanningAgent:
    """Space a limited number of sessions across the requested days.

    Pull sessions forward if waiting would miss a deadline. The plan is advice,
    never a calendar write or an assertion about available time.
    """

    def run(
        self,
        records: tuple[Record, ...],
        day: date,
        days: int,
        capacity: int,
        daily_limits: tuple[int, ...] = (),
    ) -> Proposal:
        available = list(daily_limits or (capacity,) * days)
        sessions = []
        for item in records:
            if len(sessions) >= capacity:
                break
            latest = days - 1
            if item.due:
                latest = min(latest, max(0, (item.due - day).days))
            options = [i for i in range(latest + 1) if available[i]]
            if not options:
                continue
            target = len(sessions) * days // min(len(records), capacity)
            offset = min(options, key=lambda i: abs(i - target))
            available[offset] -= 1
            sessions.append(Session(day + timedelta(days=offset), item.id))
        counts = Counter(s.day for s in sessions)
        return Proposal(
            tuple(sessions),
            len(records) - len(sessions),
            tuple(d for d, n in counts.items() if n > 1),
        )
