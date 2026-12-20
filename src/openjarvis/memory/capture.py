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
_REMEMBER = re.compile(
    r"^(?:please )?remember(?: that |: *| (?=my |I |we ))(.+)$", re.I
)
_SPLIT = re.compile(r"(?<=[.!?])\s+|\n+")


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


def _kind(text):
    return next(
        (kind for kind, pattern in _RULES if re.match(pattern, text, re.I)), None
    )


def remember(memory, scope, text, conversation="", request_id=None):
    """Answer a standalone save request from the committed state, without a model."""
    match = _REMEMBER.fullmatch(text.strip())
    if not match or "?" in text or _SPLIT.search(text.strip()):
        return None
    value = match[1].strip()
    if not scope:
        return "I need a conversation ID to save a conversation-only memory."
    try:
        with memory.connect(write=True) as db:
            if not memory.options(db)["capture"]:
                return (
                    "Memory capture is off. You can enable it in Settings under Memory."
                )
            if len(value) > 500 or _SKIP.search(value) or not safe_text(value):
                return (
                    "I skipped this memory. Review it locally in Settings under Memory."
                )
            ident = memory.insert(
                db,
                value,
                scope=scope,
                kind=_kind(value) or "fact",
                source="chat:" + (request_id or digest(text)),
                conversation=conversation,
            )
            if not ident:
                return "That statement was excluded from memory."
            record = db.execute(
                "SELECT confirmed,shared,valid_until FROM memories WHERE id=?",
                (ident,),
            ).fetchone()
            if not record["confirmed"] or record["valid_until"] is not None:
                return "This entry needs review in Settings under Memory."
            if record["shared"]:
                return "This memory is already marked as shared."
        return "Saved as a private memory. The original message stays in this chat."
    except Exception:
        logging.getLogger(__name__).warning("Personal memory save failed")
        return "I couldn't save this memory. Please check Settings under Memory."


def capture_turn(memory, scope, text, conversation="", request_id=None):
    """Background suggestions always require review, even for pasted commands."""
    try:
        if not text or len(text) > 8000 or _SKIP.search(text) or not safe_text(text):
            return
        ref = "chat:" + (request_id or digest(text))
        with memory.connect(write=True) as db:
            if not memory.options(db)["capture"]:
                return
            for line in _SPLIT.split(text.strip())[:12]:
                if "?" in line or not 3 <= len(line) <= 500:
                    continue
                kind = _kind(line)
                if kind:
                    memory.insert(
                        db,
                        line,
                        scope=scope,
                        kind=kind,
                        origin="candidate",
                        source=ref,
                        conversation=conversation,
                        confirmed=False,
                        confidence=0.65,
                    )
    except Exception:
        logging.getLogger(__name__).warning("Personal memory capture skipped")
