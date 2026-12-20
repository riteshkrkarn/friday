"""Local extraction from the current user turn only. No inference provider required."""

import logging
import re

from openjarvis.memory.personal import Scope, digest
from openjarvis.security.injection_scanner import InjectionScanner
from openjarvis.security.taint import auto_detect_taint

_SKIP = re.compile(
    r"\b(?:do not|don't|don’t|never|forget|exclude|off the record|private|hypothetical|"
    r"example|imagine|pretend|password|api key|secret|token)\b",
    re.I,
)
_RULES = (
    ("preference", r"I (?:prefer|like|usually|always|avoid)\b"),
    ("decision", r"(?:I|we) (?:decided|chose|agreed|selected)\b"),
    ("commitment", r"(?:I will|I'll|I need to|I promised|I plan to)\b"),
    ("event", r"I (?:started|finished|met|attended|joined|submitted|completed)\b"),
    ("fact", r"(?:my .{1,80} (?:is|are)|I (?:work|study|live|am))\b"),
)


def turn_scope(memory, body):
    if body.conversation_only and not body.conversation_id:
        return None
    return Scope(
        memory.scope.owner,
        body.project_id or "",
        body.conversation_id if body.conversation_only else "",
    )


def safe_text(text):
    return bool(
        text and not auto_detect_taint(text) and InjectionScanner().scan(text).is_clean
    )


def capture_turn(memory, scope, text, conversation="", request_id=None):
    """Only explicit remember commands are immediately trusted."""
    try:
        if not text or len(text) > 8000 or _SKIP.search(text) or not safe_text(text):
            return
        ref = "chat:" + (request_id or digest(text))
        with memory.connect(write=True) as db:
            if not memory.options(db)["capture"]:
                return
            for line in re.split(r"(?<=[.!?])\s+|\n+", text.strip())[:12]:
                if "?" in line or not 3 <= len(line) <= 500:
                    continue
                match = re.match(
                    r"^(?:please )?remember(?: that)?[ :]+(.+)", line, re.I
                )
                value = (match[1] if match else line).strip()
                kind = next(
                    (
                        kind
                        for kind, pattern in _RULES
                        if re.match(pattern, value, re.I)
                    ),
                    None,
                )
                if value and (kind or match):
                    memory.insert(
                        db,
                        value,
                        scope=scope,
                        kind=kind or "fact",
                        origin="user" if match else "candidate",
                        source=ref,
                        conversation=conversation,
                        confirmed=bool(match),
                        confidence=1 if match else 0.65,
                    )
    except Exception:
        logging.getLogger(__name__).warning("Personal memory capture skipped")
