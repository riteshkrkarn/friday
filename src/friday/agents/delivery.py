"""Finish a single verified delivery lookup without interpreting free text."""

from __future__ import annotations

import json

from friday.core.types import ToolCall, ToolResult
from friday.skills.integrations import ReadFailure
from friday.tools._stubs import ToolExecutor
from friday.tools.catalog import Capability
from friday.tools.delivery import UNVERIFIED, DeliveryLocationTool


def delivery_answer(
    tracking: str,
    calls: list[ToolCall],
    offered: dict[str, Capability],
    executor: ToolExecutor,
) -> tuple[str, ToolResult] | None:
    """Leave unstructured tools on the normal model-assisted path."""
    bindings = {
        name: entry
        for name, entry in offered.items()
        if type(entry.tool) is DeliveryLocationTool
    }
    call = next((c for c in calls if c.name in bindings), None)
    if call is None:
        return None

    def decline(text: str = UNVERIFIED) -> tuple[str, ToolResult]:
        return text, ReadFailure(call.name, text, success=False)

    if len(bindings) != 1:
        return decline("Which carrier should I use for this tracking number?")
    if len(calls) != 1:
        return decline()
    try:
        # A JSON object with duplicate tracking keys is ambiguous.
        pairs = json.loads(call.arguments, object_pairs_hook=tuple)
    except (TypeError, ValueError):
        return decline()
    if pairs != (("tracking", tracking),):
        return decline()

    entry = bindings[call.name]
    result = executor.execute(call, offered=offered)
    if not result.success:
        return UNVERIFIED, result
    if (
        not executor.catalog.bound(call.name, entry.tool)
        or executor.catalog.denied(call.name, entry.permissions)
        or (executor._cancel_event is not None and executor._cancel_event.is_set())
    ):
        return decline()
    location = entry.tool.verified_location(tracking, result)
    if not location:
        return decline()
    return f"Your package {tracking} is currently at {location}.", result
