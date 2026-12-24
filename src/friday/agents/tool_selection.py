"""Conservative single-tool selection for standalone Chat requests."""

from __future__ import annotations

import re

from friday.agents.context_sources import POSSIBLE_ACTION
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
    r"(?:please )?(?:use|read|check|search|look in) (?:only )?(?:my |our )?"
    r"(?P<source>[\w-]+)(?: only)? (?:for|about) [\w'-]+(?: [\w'-]+){0,10}"
    r"(?:,? leave (?:my |our )?[\w-]+ (?:alone|out|untouched))?",
    re.I,
)
_MIXED = re.compile(
    r"\b(?:and|or|then|also|plan|draft|reply|calculate|compare|research|"
    r"online|web|tasks?|projects?|reminders?|sessions?|calendar|instead|except|"
    r"unless|if|without|never|avoid|ignore|not|don't|skip)\b",
    re.I,
)


def _source(text: str) -> str | None:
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


def single_tool(question: str, entries: list[Capability]) -> Capability | None:
    """Narrow a live offer only for a recognized request and trusted binding."""
    text = question.strip().rstrip("?!.")
    if not text or len(text) > 300 or "\n" in text:
        return None
    by_name = {entry.spec.name: entry for entry in entries}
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
            scope = _source(text)
            if scope and scope in entry.spec.parameters["properties"]["source"]["enum"]:
                return entry
    return None
