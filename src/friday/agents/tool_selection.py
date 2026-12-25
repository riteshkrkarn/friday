"""Conservative single-tool selection for standalone Chat requests."""

from __future__ import annotations

import json
import re

from friday.agents.context_sources import POSSIBLE_ACTION
from friday.core.types import ToolCall
from friday.skills.approved_sources import LEARN
from friday.skills.integrations import IntegrationTool
from friday.tools.calculator import CalculatorTool
from friday.tools.catalog import Capability
from friday.tools.connected_search import (
    SOURCE_PATTERNS,
    ConnectedSearchTool,
    lookup_fallback,
    source_scope,
)
from friday.tools.delivery import TRACKING_ID
from friday.tools.item_tools import ItemStoreTool

# Full matches keep qualifiers and second requests on the general path.
_SESSIONS = r"(?:study|learning|practice) sessions?"
_NEXT = r"what should I (?:study|practice|review) next"
_STUDY = re.compile(
    r"(?:which|what) (?:practice )?(?P<pending>exercise|question) "
    r"(?:did I leave (?:unfinished|open)|is (?:still )?(?:unfinished|open)) "
    rf"(?:in|from) my {_SESSIONS}"
    rf"|based on my (?:last |recent )?{_SESSIONS},? {_NEXT}"
    rf"|{_NEXT} (?:in|from|based on) my (?:next |recent )?{_SESSIONS}",
    re.I,
)
_NUMBER = r"(?:0|[1-9][0-9]{0,11})"
_ARITHMETIC = re.compile(
    rf"(?:please )?(?:calculate|compute|evaluate|what is|what's) "
    rf"(?P<expression>-?{_NUMBER}(?: *[+*/-] *{_NUMBER}){{1,8}})",
    re.I,
)
_SOURCE_REQUEST = re.compile(
    r"(?:please )?(?:use|read|check|search|look in) (?:only )?(?P<owner>my |our )?"
    r"(?P<source>[\w-]+)(?: only)? (?:for|about) (?:the )?"
    r"(?P<topic>[\w'-]+(?: [\w'-]+){0,10}?)"
    r"(?:,? leave (?:my |our )?(?P<exclude>[\w-]+) (?:alone|out|untouched))?",
    re.I,
)
_MIXED = re.compile(
    r"\b(?:and|or|then|also|plan|draft|reply|calculate|compare|research|"
    r"online|web|tasks?|projects?|reminders?|sessions?|calendar|instead|except|"
    r"unless|if|without|never|avoid|ignore|not|don't|skip)\b",
    re.I,
)
_DATE_FIELD = r"(?:deadline|(?:submission|closing|due) date)"
_COMPARE_DATE = re.compile(
    r"do (?:my|our) (?P<topic>[\w'-]+(?: [\w'-]+){0,3}) "
    r"(?P<first>[\w-]+) and (?:my |our )?(?P<second>[\w-]+) "
    rf"(?:agree|match) (?:on|about) the {_DATE_FIELD}",
    re.I,
)
_RECORD_DATE = re.compile(
    rf"(?:what's|what is|which is) the {_DATE_FIELD} (?:in|from) "
    r"(?:my|our) (?P<topic>[\w'-]+(?: [\w'-]+){0,3}) [\w-]+",
    re.I,
)
_NOTED = re.compile(
    r"what did I (?:jot down|write) in (my|our) (notes|notebook|notion) about (.+)",
    re.I,
)
_SKIP_SOURCE = r"(?:my |our )?(?:inbox|e-?mails?|mail|gmail|notes|notion)"
_ACK = re.compile(
    rf"(?:please )?(?:do not|don['’]t|never) (?:check|read|search|open) {_SKIP_SOURCE}"
    rf"(?: (?:or|and) {_SKIP_SOURCE})?[.,!] (?:please )?(?:just|only) "
    r"(?:say|reply(?: with)?|respond with) (ok|okay|understood|acknowledged)[.!]?",
    re.I,
)
_NAMING = re.compile(
    r"(?:please )?(?:suggest|invent|give me|come up with) (?:a |one )"
    r"(?:(?:one-word|short|creative|fictional|funny) )?(?:name|nickname) "
    r"for an? (?:[a-z-]+ ){0,5}[a-z-]+[.?!]?",
    re.I,
)
_TRACKED_DELIVERY = (
    r"(?:my |the )?(?:package|parcel|delivery|shipment) "
    rf"({TRACKING_ID})"
)
_LOCATION = re.compile(
    rf"where (?:is {_TRACKED_DELIVERY}(?: now)?|did {_TRACKED_DELIVERY} end up)[?.]?",
    re.I | re.ASCII,
)


def delivery_tracking_id(question: str) -> str | None:
    """Preserve the exact ID from either complete location question."""
    if len(question) <= 120 and (match := _LOCATION.fullmatch(question.strip())):
        return match[1] or match[2]
    return None


def standalone_delivery_location(question: str) -> bool:
    return delivery_tracking_id(question) is not None


def neutral_reply(question: str) -> str | None:
    """Only echo a requested neutral acknowledgement of a no-read instruction."""
    match = _ACK.fullmatch(question.strip())
    return match[1] if match else None


def standalone_naming(question: str) -> bool:
    """Keep generation, omitting tools only for self-contained naming requests."""
    if len(question) > 180 or not _NAMING.fullmatch(question.strip()):
        return False
    return not (
        POSSIBLE_ACTION.search(question)
        or _MIXED.search(question)
        or source_scope(question) != ""
        or re.search(
            r"\b(?:my|our|your|their|this|that|these|those|from|using|based|with|"
            r"about|like|named|called|check|search|latest|saved|real|recent)\b",
            question,
            re.I,
        )
    )


def _specific_topic(topic: str) -> bool:
    return bool(re.search(r"\w{3}", topic)) and not re.search(
        r"\b(?:this|that|these|those|it|all|any|last|latest|recent|today|tomorrow|"
        r"yesterday|since|until|before|after|no|only|list|explain|summarize|find|"
        r"show|tell|how|why|when|where|what|which|who|your|their|his|her)\b",
        topic,
        re.I,
    )


def _comparison_topic(text: str) -> str | None:
    """Require two distinct, explicitly named sources and one shared topic."""
    match = _COMPARE_DATE.fullmatch(text)
    if not match or len(text) > 250 or source_scope(text) != "both":
        return None
    topic = match["topic"]
    if (
        not _specific_topic(topic)
        or _MIXED.search(topic)
        or POSSIBLE_ACTION.search(topic)
        or any(pattern.search(topic) for pattern in SOURCE_PATTERNS.values())
        or re.search(
            r"\b(?:my|our|from|other|different|newest|previous|earlier)\b", topic, re.I
        )
    ):
        return None
    if all(
        pattern.fullmatch(match["first"]) or pattern.fullmatch(match["second"])
        for pattern in SOURCE_PATTERNS.values()
    ):
        return topic
    return None


def _date_lookup(text: str) -> ToolCall | None:
    """Identify a concrete deadline request without inferring a source or topic."""
    if len(text) > 250 or "\n" in text:
        return None
    if topic := _comparison_topic(text):
        return ToolCall(
            "compare_sources",
            "connected_search",
            json.dumps({"source": "both", "query": topic}),
        )
    if noted := _NOTED.fullmatch(text):
        text = f"check {noted[1]} {noted[2]} for {noted[3]}"
    if record := _RECORD_DATE.fullmatch(text):
        if _MIXED.search(text) or POSSIBLE_ACTION.search(text):
            return None
        call = lookup_fallback(text)
        topic = record["topic"]
    else:
        match = _SOURCE_REQUEST.fullmatch(text)
        if not match:
            return None
        field = re.fullmatch(
            rf"([\w'-]+(?: [\w'-]+){{0,3}}) {_DATE_FIELD}", match["topic"], re.I
        )
        if not field:
            return None
        topic = field[1]
        call = explicit_lookup(text)
    return call if _specific_topic(topic) else None


def _source(text: str) -> str | None:
    if noted := _NOTED.fullmatch(text):
        text = f"check {noted[1]} {noted[2]} for {noted[3]}"
    if POSSIBLE_ACTION.search(text) or _MIXED.search(text):
        return None
    scope = source_scope(text)
    if scope not in SOURCE_PATTERNS:
        return None
    match = _SOURCE_REQUEST.fullmatch(text)
    if match and SOURCE_PATTERNS[scope].fullmatch(match["source"]):
        return scope
    if lookup_fallback(text):
        return scope
    return None


def explicit_lookup(question: str) -> ToolCall | None:
    """Recover a skipped, explicitly scoped read using only the user's topic."""
    text = question.strip().rstrip("?.!")
    match = _SOURCE_REQUEST.fullmatch(text)
    if not match or not match["owner"] or len(text) > 250:
        return None
    source = _source(text)
    if not source:
        return None
    if match["exclude"] and not any(
        name != source and pattern.fullmatch(match["exclude"])
        for name, pattern in SOURCE_PATTERNS.items()
    ):
        return None
    topic = match["topic"]
    if re.search(
        r"\b(?:this|that|these|those|it|anything|everything|all|only|leave|"
        r"since|until|before|after|today|yesterday|last|recent|latest)\b",
        topic,
        re.I,
    ) or not re.search(r"\w{3}", topic):
        return None
    return ToolCall(
        "verify_scoped_read",
        "connected_search",
        json.dumps({"source": source, "query": topic}),
    )


def single_tool(
    question: str, entries: list[Capability], *, task: tuple[str, str] | None = None
) -> Capability | None:
    """Narrow a live offer only for a recognized request and trusted binding."""
    text = question.strip().rstrip("?!.")
    if not text or len(text) > 300 or "\n" in text:
        return None
    by_name = {entry.spec.name: entry for entry in entries}
    if task:
        entry = by_name.get("item_store")
        if entry and entry.write_allowed and type(entry.tool) is ItemStoreTool:
            return entry
        return None
    if _STUDY.fullmatch(text):
        entry = by_name.get(LEARN)
        if entry and type(entry.tool) is IntegrationTool:
            return entry
    elif _ARITHMETIC.fullmatch(text):
        entry = by_name.get("calculator")
        if entry and type(entry.tool) is CalculatorTool:
            return entry
    elif entry := by_name.get("connected_search"):
        if type(entry.tool) is ConnectedSearchTool:
            scope = "both" if _comparison_topic(text) else _source(text)
            if scope and scope in entry.spec.parameters["properties"]["source"]["enum"]:
                return entry
    return None


def local_call(question: str, entry: Capability) -> ToolCall | None:
    """Build a read only if the existing tool can answer the whole request."""
    text = question.strip().rstrip("?.")
    if (
        entry.spec.name == "connected_search"
        and type(entry.tool) is ConnectedSearchTool
    ):
        return _date_lookup(text)
    if entry.spec.name == LEARN and type(entry.tool) is IntegrationTool:
        match = _STUDY.fullmatch(text)
        sessions = entry.tool.sessions
        if not match or not sessions:
            return None
        # The integration prioritizes the oldest pending item. For a specific
        # exercise or question it must be the only pending item of either kind.
        pending = [s.pending for s in sessions if s.pending != "none"]
        if match["pending"] and pending != [match["pending"].lower()]:
            return None
        return ToolCall("local_study", LEARN, "{}")

    if entry.spec.name == "calculator" and type(entry.tool) is CalculatorTool:
        match = _ARITHMETIC.fullmatch(text)
        if not match:
            return None
        expression = match["expression"]
        # Both calculator backends use floats. Keep all intermediate integers
        # exactly representable and leave fractions and date-like inputs alone.
        if (
            "/" in expression
            or sum(c.isdigit() for c in expression) > 14
            or re.fullmatch(r"\d{1,4}-\d{1,2}-\d{1,4}", expression)
        ):
            return None
        return ToolCall(
            "local_math", "calculator", json.dumps({"expression": expression})
        )
    return None
