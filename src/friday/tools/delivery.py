"""Opt-in delivery reads. The host supplies the connector and trusted place names."""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from friday.core.types import ToolResult
from friday.skills.integrations import ReadFailure
from friday.tools._stubs import BaseTool, ToolSpec

TRACKING_ID = r"(?=[a-z0-9-]*[0-9])[a-z0-9][a-z0-9-]{1,38}[a-z0-9]"
UNVERIFIED = (
    "I couldn't verify a single current location for this package. "
    "Please check the tracking number and the carrier's latest update."
)


@dataclass(frozen=True, slots=True)
class DeliverySnapshot:
    """A carrier's current locations, excluding history and planned stops."""

    tracking: str
    current_locations: tuple[str, ...]
    checked_at: datetime
    complete: bool


@dataclass(slots=True, kw_only=True)
class _LocationResult(ToolResult):
    snapshot: DeliverySnapshot


class DeliveryLocationTool(BaseTool):
    """A read-only binding for a host-configured carrier, with no default service."""

    is_local = False
    untrusted_output = True
    direct_chat_only = True

    def __init__(
        self,
        name: str,
        lookup: Callable[[str], DeliverySnapshot],
        locations: Mapping[str, str],
        *,
        max_age: timedelta,
    ):
        if max_age <= timedelta(0):
            raise ValueError("A positive freshness window is required")
        self._lookup = lookup
        self._max_age = max_age
        self._locations = dict(locations)
        self.tool_id = name
        self._spec = ToolSpec(
            name=name,
            description="Find the current location of a delivery by tracking number.",
            parameters={
                "type": "object",
                "properties": {"tracking": {"type": "string"}},
                "required": ["tracking"],
                "additionalProperties": False,
            },
            data_destinations=["delivery_service"],
            required_capabilities=["network:fetch"],
        )

    @property
    def spec(self) -> ToolSpec:
        return self._spec

    def _location(self, snapshot: DeliverySnapshot, tracking: str) -> str | None:
        if (
            type(snapshot) is not DeliverySnapshot
            or snapshot.complete is not True
            or type(snapshot.tracking) is not str
            or snapshot.tracking != tracking
            or type(snapshot.current_locations) is not tuple
            or len(snapshot.current_locations) != 1
            or type(snapshot.checked_at) is not datetime
            or snapshot.checked_at.utcoffset() is None
        ):
            return None
        age = datetime.now(timezone.utc) - snapshot.checked_at
        if age < timedelta(0) or age > self._max_age:
            return None

        # Never render arbitrary upstream text, even from a successful lookup.
        code = snapshot.current_locations[0]
        if type(code) is not str or not code.strip():
            return None
        label = self._locations.get(code)
        if (
            type(label) is not str
            or not label.strip()
            or not re.fullmatch(r"[\w ,’'()-]{1,100}", label)
        ):
            return None
        return label.strip()

    def execute(self, **params) -> ToolResult:
        tracking = params.get("tracking")
        if (
            set(params) != {"tracking"}
            or type(tracking) is not str
            or not re.fullmatch(TRACKING_ID, tracking, re.I | re.ASCII)
        ):
            return ReadFailure(self.tool_id, UNVERIFIED, success=False)
        try:
            snapshot = self._lookup(tracking)
            label = self._location(snapshot, tracking)
        except Exception:
            # Neither connector exceptions nor carrier payloads belong in Chat.
            label = None
        if label is None:
            return ReadFailure(self.tool_id, UNVERIFIED, success=False)
        return _LocationResult(self.tool_id, label, snapshot=snapshot)

    def verified_location(self, tracking: str, result: ToolResult) -> str | None:
        """Recheck the executor's evidence and freshness at the point of use."""
        if (
            type(result) is not _LocationResult
            or result.tool_name != self.tool_id
            or result.success is not True
            or result.metadata.get("arguments") != {"tracking": tracking}
            or any(
                result.metadata.get(flag)
                for flag in (
                    "outcome_unknown",
                    "injection_flagged",
                    "recovered_receipt",
                    "deduplicated",
                    "cancelled",
                    "_taint",
                )
            )
        ):
            return None
        label = self._location(result.snapshot, tracking)
        return label if label and result.content == label else None
