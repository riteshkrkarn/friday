"""A specialist gets a one-use read for each source approved by Friday."""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import date
from typing import Callable

from openjarvis.agents.context_sources import usable_page
from openjarvis.core.types import ToolCall, ToolResult
from openjarvis.tools.item_tools import ItemStoreTool
from openjarvis.tools.web_search import WebSearchTool

from .routing import MAX_LINKS, Objective

LIMIT = 24


@dataclass(frozen=True)
class Record:
    id: str
    title: str
    kind: str
    status: str
    due: date | None


@dataclass(frozen=True)
class Evidence:
    records: tuple[Record, ...] = ()
    page: str = ""
    truncated: bool = False
    reused: bool = False


class SourceError(Exception):
    """Only controlled messages from this boundary are shown in chat."""


def _project(raw: str, status: str, *, projects_only=False) -> Evidence:
    rows = json.loads(raw)
    if not isinstance(rows, list) or len(rows) > LIMIT + 1:
        raise ValueError
    records = {}
    for row in rows:
        if not isinstance(row, dict) or row.get("status") != status:
            raise ValueError
        identity, title, kind = row["id"], row["title"], row["item_type"]
        if not (
            isinstance(identity, str)
            and identity.isalnum()
            and len(identity) <= 64
            and isinstance(title, str)
            and title.strip()
            and kind in ("project", "task", "achievement", "hackathon")
        ):
            raise ValueError
        due = date.fromisoformat(row["due_date"]) if row["due_date"] else None
        if identity in records:
            raise ValueError
        if projects_only:
            if status != "done" or kind != "project":
                raise ValueError
        elif status == "done" and row.get("needs_update") is not True:
            raise ValueError
        records[identity] = Record(
            identity, " ".join(title.split())[:140], kind, status, due
        )
    return Evidence(tuple(records.values())[:LIMIT], truncated=len(rows) > LIMIT)


Read = Callable[[str], Evidence]


def grant(plan: Objective, role: str, executor, results: list[ToolResult]) -> Read:
    """Bind the type, arguments and budget here, outside specialist control."""
    allowed = {}
    if role in plan.roles:
        if role == "workload":
            allowed = {key: {"status": key} for key in ("open", "in_progress")}
        elif role == "portfolio":
            filters = (
                {"item_type": "project"}
                if plan.projects_only
                else {"needs_update": True}
            )
            allowed = {"updates": {"status": "done", **filters}}
        elif role == "research":
            allowed = {
                str(i + 1): {"query": url}
                for i, url in enumerate(plan.urls[:MAX_LINKS])
            }
    web = role == "research"
    name, required = (
        ("web_search", WebSearchTool) if web else ("item_store", ItemStoreTool)
    )

    def read(key: str) -> Evidence:
        if key not in allowed:
            raise SourceError("Source outside the assignment or already checked")
        params = allowed.pop(key)
        if not web:
            params.update(action="list", limit=LIMIT + 1)
        if type(executor._tools.get(name)) is not required:
            raise SourceError("Required built-in tool is unavailable")
        if executor._cancel_event is not None and executor._cancel_event.is_set():
            raise SourceError("Request stopped")
        call = ToolCall(id=f"{role}_{key}", name=name, arguments=json.dumps(params))
        try:
            result = executor.execute(call)
        except Exception:
            raise SourceError("Source check failed") from None
        results.append(result)
        metadata = result.metadata
        if not result.success and "_rate_limit_delay" in metadata:
            delay = metadata["_rate_limit_delay"]
            if type(delay) is int and delay > 0:
                unit = "second" if delay == 1 else "seconds"
                raise SourceError(
                    f"Tool rate limit reached. Wait at least {delay} {unit} "
                    "before retrying."
                )
            raise SourceError("Tool rate limit reached. Try again later.")
        if not result.success or metadata.get("outcome_unknown"):
            raise SourceError("Source check was unsuccessful")
        try:
            args = metadata["arguments"]
            if (
                result.tool_name != name
                or metadata.get("injection_flagged")
                or any(args.get(k) != v for k, v in params.items())
            ):
                raise ValueError
            if web:
                if not usable_page(result):
                    raise ValueError
                return Evidence(
                    page=result.content[:4000],
                    reused=bool(metadata.get("deduplicated")),
                )
            if not metadata.get("_verified_item_source"):
                raise ValueError
            return _project(
                result.content, params["status"], projects_only=plan.projects_only
            )
        except (KeyError, TypeError, ValueError, AttributeError):
            result.success = False
            raise SourceError("Source returned unusable evidence") from None

    return read
