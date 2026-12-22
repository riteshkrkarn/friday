"""Interpret a multi-step request before reading any private records."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, replace
from datetime import timedelta

from openjarvis.core.types import Message, Role
from openjarvis.memory.capture import safe_text
from openjarvis.tools.connected_search import SOURCE_PATTERNS, source_scope

from .availability import Limit, parse_limit
from .interpretation import SESSION_QUESTION, resolve
from .language import NUMBER, number
from .routing import MAX_SESSIONS, Objective, restricted

# These signals restrict which operations can be proposed. No tool identity,
# address, search result, or permission can be supplied by generated text.
_PLAN = re.compile(
    r"\b(?:plan(?:ning)?|organi[sz]e|prioriti[sz]e|schedule|structure|arrange|"
    r"agenda|priorities|fit|tackle|focus|map out|work on|do first)\b",
    re.I,
)
_REPLY = re.compile(
    r"\b(?:repl(?:y|ies|ying)|respond|response|write back|"
    r"answer (?:it|them|him|her))\b",
    re.I,
)
_NEGATIVE = re.compile(
    r"\b(?:don['’]t|do not|never|without|avoid|skip|exclude|ignore|not|no)\b"
    r"[^.,;!?\n]{0,48}\b(?:gmail|e-?mails?|inbox|mail|messages?|notion|notes?|wiki|"
    r"repl(?:y|ies)|respond|draft|plan|tools?|tasks?|sources?|delegation)\b",
    re.I,
)
_PRIVATE = re.compile(
    r"\b(?:offline|local(?:ly)?(?: only)?|privately|no cloud|no model|"
    r"(?:never|without|do not|don['’]t)\b.{0,40}\b(?:cloud|sharing|model))\b",
    re.I,
)
_COUNT = re.compile(
    rf"\b({NUMBER}|a single|a|single|no)[ -](?:(?:work|study|focus) )?sessions?\b",
    re.I,
)
_PROMPT = """Identify a connected, read-only workflow in the user's request.
Return just this JSON shape with no extra fields:
{"source":"both","query":"conference","plan":"today","reply":true}
source: gmail for private messages, notion for personal notes, both only when
both are requested. query: copy one to four distinctive topic or sender words
verbatim from the request. Use "" for general or recent checks. Omit app names,
actions, date filters and generic words. plan: today for planning a day or
choosing priorities, tomorrow, week, or none when no work plan was requested.
reply: true only to prepare a reply to an email for review. A draft is local.
Return {"clarify":true} for hypothetical, negated or unrelated requests.
Never suggest a tool call, destination, send, permission or change."""


@dataclass(frozen=True)
class Workflow:
    sources: tuple[str, ...]
    plan: str
    reply: bool
    query: str = ""
    blocked: bool = False
    infer: bool = False


def candidate(text, history=()):
    sources = tuple(
        name for name, pattern in SOURCE_PATTERNS.items() if pattern.search(text)
    )
    plan = bool(_PLAN.search(text))
    reply = bool(_REPLY.search(text))
    if not sources:
        return None
    horizon = re.search(
        r"\b(?:day|week|today|tomorrow|time|sessions?|tasks?|priorities|workload|"
        r"agenda|morning|afternoon|evening|tonight|first|next)\b",
        text,
        re.I,
    )
    # Let the interpreter distinguish a second goal from an ordinary lookup
    # when the user describes the outcome without naming a plan or reply.
    follow = re.split(r"(?:\b(?:then|and|also)\b|[;.?!])\s+(?=\w)", text, flags=re.I)
    infer = not (plan or reply) and any(
        re.search(r"\b(?:draft|wording|write|say back|send back)\b", clause, re.I)
        or (
            horizon
            and re.search(
                r"\b(?:spend|work|start with|should I|priorit\w*|make time)\b",
                clause,
                re.I,
            )
        )
        for clause in follow[1:]
    )
    if not infer and not (reply or (plan and horizon)):
        return None
    scope = (
        "tomorrow"
        if re.search(r"\btomorrow\b", text, re.I)
        else ("week" if re.search(r"\bweek\b", text, re.I) else "today")
    )
    access = source_scope(text)
    if access in sources:
        sources = (access,)
    blocked = (
        len(text) > 1200
        or access is None
        or any(
            _NEGATIVE.search(m.text) or restricted(m.text)
            for m in history
            if m.role == Role.USER
        )
        or _NEGATIVE.search(text)
        or restricted(text)
        and not _PRIVATE.search(text)
        or re.search(
            r"https?://|[<>]|\b(?:hypothetical|example of|translate|pretend|"
            r"password|secret|api key|access token|yesterday|next week)\b",
            text,
            re.I,
        )
    )
    return Workflow(
        sources,
        scope if plan or (infer and horizon) else "none",
        reply,
        blocked=bool(blocked),
        infer=infer,
    )


def private(text):
    return bool(_PRIVATE.search(text))


def prepare_workflow(turn):
    """A session correction can reuse user-authored intent but no prior evidence."""
    history = turn.state.active
    request = candidate(turn.text, history)
    if request or len(history) < 2:
        return request, turn
    user, answer = history[-2:]
    if (
        user.role != Role.USER
        or answer.role != Role.ASSISTANT
        or not answer.text.startswith("I searched connected sources. Recheck")
    ):
        return None, turn
    correction = re.fullmatch(
        rf"(?:actually[ ,]+)?(?:make (?:it|that) |only |just )?({NUMBER})"
        r"(?: (?:work |study |focus )?sessions?)(?: instead)?[.!]?",
        turn.text.strip(),
        re.I,
    )
    previous = candidate(user.text, history[:-2])
    if not correction or not previous or previous.plan == "none" or previous.blocked:
        return None, turn
    revised = _COUNT.sub("", user.text) + f". {correction[1]} sessions."
    return previous, replace(turn, text=revised)


_GENERAL = set(
    """
    a an the and my your our in on with around from across of at about for by
    me please can could you i have only just up to it this that them check
    compare cross look through read using use go over scan review see against
    day today tonight tomorrow week morning evening time available availability
    session sessions work focus study free slot slots single no as then what
    should do first next need done help make give get suggest prepare write
    draft drafting back answer reply respond response approval approve before
    sending send anything latest recent prioritize locally offline keep private
    organize workload
""".split()
)


def _topic(text):
    text = re.sub(
        rf"\b{NUMBER} (?:hours?|minutes?|mins?|hrs?)\b", " ", text, flags=re.I
    )
    text = re.sub(r"['’]s\b", "", text)
    text = re.sub(
        r'\b(?:saying|that says|with the words)\s+["“][^"”]+["”]', "", text, flags=re.I
    )
    for expression in (*SOURCE_PATTERNS.values(), _PLAN, _COUNT):
        text = expression.sub(" ", text)
    return [w for w in re.findall(r"\w+", text.casefold()) if w not in _GENERAL]


def interpret(request, text, generate, usage):
    if request.blocked or not safe_text(text):
        return None
    if request.infer:
        if not generate or private(text):
            return None
        return model_workflow(request, text, generate, usage)
    words = _topic(text)
    if generate is None or private(text):
        return replace(request, query=" ".join(words[:4])[:120])
    # An explicit, general request has no search keywords. Availability and
    # planning language must never become a filter on the user's inbox.
    if not words and re.search(
        r"\b(?:check|compare|draft|read|plan|review|summari[sz]e|look)\b", text, re.I
    ):
        return request
    if len(words) == 1 and re.search(
        r"\b(?:check|read|find|search|compare|look)\b", text, re.I
    ):
        return replace(request, query=words[0][:120])
    return model_workflow(request, text, generate, usage)


def model_workflow(request, text, generate, usage):
    words = _topic(text)
    try:
        response = generate(
            [
                Message(role=Role.SYSTEM, content=_PROMPT),
                Message(role=Role.USER, content=json.dumps({"request": text})),
            ],
            interpretation=True,
        )
        for k in usage:
            n = (response.get("usage") or {}).get(k)
            if type(n) is int and n >= 0:
                usage[k] += n
        if response.get("tool_calls") or response.get("finish_reason") in (
            "length",
            "error",
        ):
            return None
        data = json.loads(response["content"])
        if not isinstance(data, dict) or data.keys() != {
            "source",
            "query",
            "plan",
            "reply",
        }:
            return None
        # A model cannot widen the named scope, add a reply or invent a topic.
        query = data["query"]
        if (
            data["source"]
            != ("both" if len(request.sources) == 2 else request.sources[0])
            or type(data["reply"]) is not bool
            or (not request.infer and data["reply"] is not request.reply)
            or (not request.infer and data["plan"] != request.plan)
            or data["plan"] not in (request.plan, "none")
            or (data["plan"] == "none" and not data["reply"])
            or (data["reply"] and "gmail" not in request.sources)
            or not isinstance(query, str)
            or not re.fullmatch(r"[\w .'-]{0,120}", query)
            or not set(re.findall(r"\w+", query.casefold())).issubset(
                re.findall(r"\w+", text.casefold())
            )
        ):
            return None
        return replace(
            request,
            plan=data["plan"],
            reply=data["reply"],
            query=" ".join(_topic(query)) or (words[0] if len(words) == 1 else ""),
        )
    except Exception:
        return None


def objective(request, turn, saved, generate):
    """Use the existing planning policy and relevant, dated availability."""
    day = turn.state.day
    tomorrow = request.plan == "tomorrow"
    week = request.plan == "week"
    counts = _COUNT.findall(turn.text)
    count = None
    if counts:
        values = {
            1
            if c.lower() in ("a single", "single", "a")
            else 0
            if c.lower() == "no"
            else number(c)
            for c in counts
        }
        if len(values) != 1 or max(values) > MAX_SESSIONS:
            return Objective("clarify", day, clarification=SESSION_QUESTION), {}
        count = values.pop()
    plan = Objective(
        "plan",
        day + timedelta(days=int(tomorrow)),
        7 if week else 1,
        count if count is not None else (5 if week else 3),
        explicit_sessions=count is not None,
        reference_day=day,
    )
    inline = None
    for clause in re.split(r"[,;.!?\n]+|\b(?:and|but|then)\b", turn.text, flags=re.I):
        parsed = parse_limit(clause)
        if parsed:
            inline = parsed
    if count is not None:
        inline = Limit("this week" if week else request.plan, count)
    elif (
        re.search(
            r"\b(?:hours?|minutes?|mins?|hrs?|busy|booked|unavailable)\b",
            turn.text,
            re.I,
        )
        and not inline
    ):
        return Objective("clarify", day, clarification=SESSION_QUESTION), {}
    return resolve(
        replace(turn, goal=plan, inline=inline, revision=False),
        saved=saved,
        generate=generate,
    )
