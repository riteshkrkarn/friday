"""Turn explicit availability into limits for read-only plans."""

from __future__ import annotations

import re
from dataclasses import dataclass, replace
from datetime import datetime, timedelta

from .language import NUMBER, number

MAX_SESSIONS = 7


@dataclass(frozen=True)
class Limit:
    period: str
    count: int | None
    window: str = ""


_WEEKDAYS = "monday tuesday wednesday thursday friday saturday sunday".split()
_PERIOD = (
    r"today|tonight|tomorrow|this week|daily|weekly|(?:per|each|every|a) (?:day|week)"
    r"|(?:on )?(?:weekend|weekday|" + "|".join(_WEEKDAYS) + r")s?"
)
_COUNT = re.compile(
    r"(?:i (?:only )?(?:can (?:only )?(?:do|fit in|manage|work|handle)|"
    r"have(?: only)?(?: time for| room for)?|prefer|want)|"
    r"(?:limit me to|at most|only|just|no more than)) "
    rf"(?:at most |only |just |a maximum of )?({NUMBER}) "
    rf"(?:(?:work|study|focus) )?sessions?(?: ({_PERIOD}))?"
)
_OFF = re.compile(
    r"(?:please )?(?:do not (?:plan|schedule)|don't (?:plan|schedule)|"
    r"no|avoid|never schedule) (?:any )?(?:work|anything|(?:work |study )?sessions?)"
    rf" ({_PERIOD})"
)
_BUSY = re.compile(
    r"(?:i (?:cannot|can't|won't) (?:work|study|do any work)|"
    r"i (?:have no time|have no availability)|"
    rf"i(?: am|'m) (?:unavailable|not available|fully booked|off)) ({_PERIOD})"
)
_FREE = re.compile(
    rf"i(?: have|'ve got) (?:only )?({NUMBER}) (?:free |available )"
    r"(evening|morning|afternoon)s?(?: this week)?"
)
_DURATION = re.compile(
    rf"(?:i (?:only )?have )?(?:only |just )?({NUMBER}) (?:free )?"
    r"(hour|minute)s?(?: (?:free|available))?(?: (today|tonight|tomorrow))?"
)
_WINDOW = re.compile(
    r"i (?:prefer (?:to )?|usually |can only )(?:work|study|working|studying) "
    r"(?:in the (evening|morning|afternoon)s?|(after (?:work|class)))"
)
_DAY_REQUEST = (
    r"(?:(?:can|could|would) you (?:please )?|how (?:can|should) i |please )?"
    r"(?:plan|structure|organi[sz]e) my day"
)
# Require both parts of a travel or empty-calendar statement. Neither
# travelling nor having nothing scheduled is itself a request for rest.
_DAY_OFF = (
    r"(?:i(?:'m| am) taking (?:today off|the day off today)|"
    r"i(?:'ve| have) taken today off|i need today off|today is my day off|"
    r"nothing on my schedule today(?:,? please)?[.!] i need the day off|"
    r"today(?:'s| is) (?:fully|completely) booked (?:with|for) travel[.!] "
    r"(?:i have )?(?:no|zero) time (?:for (?:work|study)|to (?:work|study)))"
)
_REST_REQUEST = re.compile(
    rf"(?:{_DAY_OFF}[.!] {_DAY_REQUEST}[.?!]?|{_DAY_REQUEST}[.?!] {_DAY_OFF}[.!]?)"
)
_BOUNDED_DAY = re.compile(
    rf"{_DAY_REQUEST}"
    r"(?: with (?:only|just|at most) |"
    r"(?P<statement>[?.!,] i (?:only )?have) (?:space|room|time) for "
    r"(?:only |just |at most )?)"
    rf"(?P<count>{NUMBER}|a(?: single)?) (?:work |study |focus )?"
    r"(?P<unit>blocks?|slots?|sessions?)[.?!]?"
)
_CAPACITY = re.compile(
    r"my capacity (today|tomorrow) is (?:only |just |at most )?"
    rf"(?P<count>{NUMBER}|a(?: single)?) (?:work|study|focus) "
    r"(?P<unit>blocks?|slots?|sessions?)"
)
_SESSION_COUNT = rf"(?P<count>{NUMBER}) (?:work |study |focus )?(?P<unit>sessions?)"
_TODAY_LIMITS = (
    re.compile(
        r"(?:i(?:'ve| have) only got time for|i can squeeze in|keep it to) "
        rf"{_SESSION_COUNT} today"
    ),
    re.compile(rf"{_SESSION_COUNT} (?P<verb>is|are) all i can manage today"),
    re.compile(rf"today's limit is {_SESSION_COUNT}"),
)
_ALL_DAY = re.compile(
    r"(?:i(?:'m| am) busy all day today|today is (?:completely|fully) booked|"
    r"keep today free|i (?:won't|will not) have any time to (?:work|study) today)"
)


def _counted_limit(match: re.Match, period: str) -> Limit | None:
    raw = match["count"]
    count = 1 if raw in ("a", "a single") else number(raw)
    plural = match["unit"].endswith("s")
    if count > MAX_SESSIONS or plural != (count != 1):
        return None
    verb = match.groupdict().get("verb")
    if verb and (verb == "are") != plural:
        return None
    return Limit(period, count)


def _bounded_day(text: str, *, allow_statement: bool = False) -> Limit | None:
    # A statement can constrain a plan, but cannot initiate one. Match the
    # entire turn before splitting so exceptions and questions stay intact.
    if len(text) > 500:
        return None
    line = " ".join(text.lower().replace("’", "'").split())
    if _REST_REQUEST.fullmatch(line) or (
        allow_statement and re.fullmatch(_DAY_OFF, line.rstrip(".!"))
    ):
        return Limit("today", 0)
    match = _BOUNDED_DAY.fullmatch(line)
    if not match or (match["statement"] and line.endswith("?")):
        return None
    return _counted_limit(match, "today")


def parse_limit(sentence: str, *, whole_turn: bool = True) -> Limit | None:
    line = " ".join(sentence.lower().replace("’", "'").split()).rstrip(".!")
    line = re.sub(r"^(?:actually|correction|update)[,:]? ", "", line)
    line = re.sub(r"\ba (?:single )?(?=(?:work |study )?session\b)", "one ", line)
    if whole_turn:
        if capacity := _CAPACITY.fullmatch(line):
            return _counted_limit(capacity, capacity[1])
        # A clause inside a quotation, condition or exception cannot set a cap.
        if _ALL_DAY.fullmatch(line):
            return Limit("today", 0)
        for pattern in _TODAY_LIMITS:
            if match := pattern.fullmatch(line):
                return _counted_limit(match, "today")
    if match := _COUNT.fullmatch(line):
        count, period = number(match[1]), match[2] or "today"
    elif match := _OFF.fullmatch(line) or _BUSY.fullmatch(line):
        count, period = 0, match[1]
    elif match := _FREE.fullmatch(line):
        return Limit("this week", number(match[1]), match[2])
    elif match := _DURATION.fullmatch(line):
        amount = number(match[1])
        if not amount:
            return Limit("today", 0)
        unit = match[2] if amount == 1 else match[2] + "s"
        return Limit("duration", None, f"{amount} {unit} {match[3] or 'today'}")
    elif match := _WINDOW.fullmatch(line):
        return Limit("window", None, match[1] or match[2])
    else:
        return None
    period = period.removeprefix("on ")
    if period == "tonight":
        return Limit("today", count, "evening")
    if period not in ("today", "tomorrow", "this week"):
        if period.endswith(" day") or period == "daily":
            period = "day"
        elif period.endswith(" week") or period == "weekly":
            period = "week"
        else:
            period = period.rstrip("s")
    return Limit(period, count)


def split_request(text: str):
    """Accept a plan and an availability clause in either order."""
    if ":" not in text and len(text) <= 500:
        if limit := _bounded_day(text):
            return "plan my day", limit
        clauses = re.split(r"(?:[.!;]|,? but|,? and|,) +", text, flags=re.I)
        if len(clauses) == 2:
            for index in (0, 1):
                if limit := parse_limit(clauses[index]):
                    return clauses[1 - index], limit
    return text, None


def statements(text):
    # Keep an inline limit on subsequent revisions of the same plan.
    if limit := _bounded_day(text, allow_statement=True):
        yield limit
        return
    if re.match(r"(?:please )?plan (?:my |the )?(?:day|week)[,.!] ", text, re.I):
        _, inline = split_request(text)
        if inline:
            yield inline
            return
    lines = re.split(r"[.!;\n]+|,? (?:but|and) ", text.strip().rstrip(".!"), flags=re.I)
    for line in lines:
        # Never derive capacity from a question, quotation or hypothetical.
        if limit := parse_limit(line, whole_turn=len(lines) == 1):
            yield limit


def permits_recall(prior):
    return not any(
        re.search(
            r"\b(?:do not|don['’]t|never|without|ignore|no)\b.{0,40}"
            r"\b(?:memor(?:y|ies)|saved preferences)\b",
            m.text,
            re.I,
        )
        for m in prior
        if m.role == "user"
    )


def saved_limits(memory, scope, request_id, conversation_id, now):
    """Local, scoped text lookup. Only typed limits leave this function."""
    from friday.memory.capture import safe_text
    from friday.memory.controls import record_use
    from friday.memory.search import search

    options = memory.options()
    if not (options["recall"] and options["cloud"]):
        return ()
    rows = search(
        memory,
        "session work available unavailable study",
        scope=scope,
        cloud=True,
        semantic=False,
        limit=24,
    )
    selected = []
    limits = []
    for row in rows:
        if row["kind"] not in ("fact", "preference") or not safe_text(row["text"]):
            continue
        limit = parse_limit(row["text"])
        if not limit:
            continue
        if limit.period in ("today", "tomorrow", "this week", "duration"):
            # Never carry a relative memory over to a new local day.
            if datetime.fromtimestamp(row["occurred"], now.tzinfo).date() != now.date():
                continue
        selected.append(row)
        limits.append(limit)
    if selected and record_use(memory, selected, scope, request_id, conversation_id):
        return tuple(limits)
    return ()


def constrain(
    plan,
    turns,
    saved=(),
    inline=None,
    *,
    inferred=None,
    carried_limit=None,
    prior_limits=(),
):
    """Recent user statements supersede saved preferences for the same period."""
    current = {}
    if carried_limit is not None:
        current["today"] = Limit("today", carried_limit)
    revisions = dict(prior_limits)
    for index, text in enumerate(turns[-9:], 1):
        if inferred and inferred[0] == index:
            limit = inferred[1]
            current[limit.period] = limit
        if index in revisions:
            limit = revisions[index]
            current[limit.period] = limit
        else:
            for limit in statements(text):
                current[limit.period] = limit
    if inline:
        current[inline.period] = inline
    defaults = {}
    for limit in saved:
        if limit.period in current:
            continue
        if limit.period in defaults and defaults[limit.period] != limit:
            return replace(
                plan,
                clarification=(
                    "Saved limits conflict. How many sessions should I use? "
                    "No work was delegated."
                ),
            )
        defaults[limit.period] = limit
    limits = {**defaults, **current}
    if not limits:
        return plan
    window = plan.window or next(
        (
            v.window
            for v in reversed(limits.values())
            if v.window and v.period != "duration"
        ),
        "",
    )
    total = plan.sessions
    week = limits.get("this week", limits.get("week"))
    if week:
        total = min(total, week.count)
    daily = []
    for offset in range(plan.days):
        day = (plan.day + timedelta(days=offset)).weekday()
        periods = ["day", "weekend" if day >= 5 else "weekday", _WEEKDAYS[day]]
        relative = (plan.day - (plan.reference_day or plan.day)).days + offset
        if 0 <= relative < 2:
            periods.append(("today", "tomorrow")[relative])
        specific = [current[p] for p in periods if p in current]
        fallback = [defaults[p] for p in periods if p in defaults]
        allowed = specific or fallback
        capacity = allowed[-1].count if allowed else total
        if week and week.window:
            capacity = min(capacity, 1)
        daily.append(min(total, capacity))
    duration = current.get("duration")
    target = "today" if plan.reference_day in (None, plan.day) else "tomorrow"
    if duration and duration.window.endswith("tomorrow") != (target == "tomorrow"):
        duration = None
    if duration and plan.days == 1 and daily[0]:
        if not plan.explicit_sessions and (
            target not in current or (inline and inline.period == "duration")
        ):
            return replace(
                plan,
                clarification=(
                    f"You have {duration.window}. How many sessions should I plan? "
                    "For example, say “Make it one session”. No work was delegated."
                ),
            )
        window = " · ".join(part for part in (window, duration.window) if part)
    return replace(
        plan, sessions=min(total, sum(daily)), daily_limits=tuple(daily), window=window
    )
