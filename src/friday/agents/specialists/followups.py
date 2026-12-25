"""Resolve a chat turn once, before selecting memory or reading any tools."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from typing import Sequence

from friday.agents.context_sources import DUE, LIST, POSSIBLE_ACTION
from friday.agents.daily import reports_for
from friday.agents.working_context import (
    ORDINAL,
    WorkingContext,
    ordered_ids,
    select_id,
)
from friday.core.types import Message, Role, ToolCall
from friday.tools.item_intent import PICK_ITEM, ItemIntent, item_intent

from .availability import Limit, parse_limit
from .interpretation import (
    DATE_QUESTION,
    SESSION_QUESTION,
    planning_candidate,
    possible_revision,
    single_session_revision,
)
from .language import NUMBER, number
from .routing import MAX_SESSIONS, Objective, propose, restricted

_RESET = re.compile(
    r"^(?:new topic|start over|forget that|change of plans)\b[.,:! ]*", re.I
)
_CORRECTION = re.compile(r"^(?:actually|correction|no|instead|wait)[,:]? +", re.I)
_COUNT = re.compile(
    rf"(?:(?:make (?:it|that)(?: a)?|just|only|let's do) )?({NUMBER})"
    r"(?:[ -](?:work |focus |study )?sessions?(?: plan)?)?(?: instead)?",
    re.I,
)
_WHEN = re.compile(
    r"(?:(?:what about|how about|same for|plan(?: for)?|move (?:it|that|the plan) to|"
    r"make (?:it|that)|do (?:it|that) for) )?(today|tomorrow|this week)(?: instead)?",
    re.I,
)
_REPEAT = re.compile(
    r"(?:again|same again|(?:show|run|refresh|repeat|redo) (?:it|that)(?: again)?)",
    re.I,
)
_MOVE_ONE = re.compile(r"move (.+?) to (today|tomorrow)", re.I)


@dataclass(frozen=True)
class Turn:
    state: WorkingContext
    text: str
    goal: Objective | None = None
    inline: Limit | None = None
    candidate: bool = False
    revision: bool = False
    revises_plan: bool = False
    reports: tuple[str, ...] = ()
    report_day: str = ""
    item_id: str = ""
    update: ItemIntent | None = None
    prior_limits: tuple[tuple[int, Limit], ...] = ()

    @property
    def planning(self):
        return "planner" in self.goal.roles if self.goal else self.candidate

    @property
    def handled(self):
        return bool(
            self.goal or self.candidate or self.reports or self.item_id or self.update
        )

    def ask(self, question):
        return replace(
            self, goal=Objective("clarify", self.state.day, clarification=question)
        )


def _normal(text):
    return " ".join(text.replace("’", "'").split()).rstrip(".!?")


def _period(day, when):
    return day + timedelta(days=1) if when.lower() == "tomorrow" else day


def _shift(goal, day, when):
    week = when.lower() == "this week"
    count = goal.sessions if goal.explicit_sessions else (5 if week else 3)
    return Objective(
        "plan",
        _period(day, when),
        days=7 if week else 1,
        sessions=count,
        explicit_sessions=goal.explicit_sessions,
        reference_day=day,
    )


def _scope(goal, day):
    if goal.days == 7:
        return "this week"
    return "tomorrow" if goal.day > day else "today"


def _contextual_limit(text, plan, day):
    """An undated reply to tomorrow's plan belongs to tomorrow."""
    if plan.kind == "plan" and plan.days == 1 and plan.day == day and not plan.urls:
        if revision := single_session_revision(text):
            return revision
    limit = parse_limit(text)
    if (
        not limit
        or plan.day == day
        or re.search(r"\b(today|tonight|tomorrow)\b", text, re.I)
    ):
        return limit
    if limit.period == "today":
        return replace(limit, period="tomorrow")
    if limit.period == "duration":
        return replace(limit, window=limit.window.removesuffix("today") + "tomorrow")
    return limit


def _prior_plan(state):
    """Replay only a continuous chain of user requests and their corrections."""
    goal = None
    day = state.day
    limits = []
    turns = state.active
    users = [(i, m) for i, m in enumerate(turns) if m.role == Role.USER][-8:]
    for position, (i, msg) in enumerate(users, 1):
        text = _RESET.sub("", msg.text.strip())
        base, _ = propose(text, day)
        body = _CORRECTION.sub("", _normal(text))
        if base and "planner" in base.roles:
            goal = base
        elif goal and (when := _WHEN.fullmatch(body)):
            goal = _shift(goal, day, when[1])
        elif goal and (count := _COUNT.fullmatch(body)):
            n = number(count[1])
            if n <= MAX_SESSIONS:
                asked = (
                    i
                    and turns[i - 1].role == Role.ASSISTANT
                    and ("how many" in turns[i - 1].text.lower())
                )
                if (
                    asked
                    or _CORRECTION.match(text)
                    or "instead" in body.lower()
                    or not base
                ):
                    limits.append((position, Limit(_scope(goal, day), n)))
                goal = replace(goal, sessions=n, explicit_sessions=True)
        elif goal and (limit := _contextual_limit(text, goal, day)):
            limits.append((position, limit))
            # A repeated plan must not restore the original request's window
            # over the user's later, explicit correction.
            if limit.period == _scope(goal, day) and limit.window:
                goal = replace(goal, window=limit.window)
            if limit.period == "duration" and goal.days == 1:
                when = "tomorrow" if limit.window.endswith("tomorrow") else "today"
                goal = _shift(goal, day, when)
        elif goal and (
            possible_revision(text)
            or _REPEAT.fullmatch(body)
            or ORDINAL.fullmatch(body)
        ):
            continue
        elif body.lower() in ("plan tomorrow", "plan for tomorrow"):
            goal = _shift(Objective("plan", day), day, "tomorrow")
        elif planning_candidate(text):
            goal = Objective(
                "plan", day, days=7 if re.search(r"\bweek\b", text, re.I) else 1
            )
        else:
            goal = None
    return goal, tuple(limits)


def _pick(turn, ordinal, plan):
    """Resolve an ordered list only in the immediately preceding display."""
    active = turn.state.active
    if (
        len(active) < 2
        or active[-1].role != Role.ASSISTANT
        or active[-2].role != Role.USER
    ):
        return turn.ask(PICK_ITEM)
    pending = active[-1].text == PICK_ITEM
    display = active[:-2] if pending else active
    if (
        len(display) < 2
        or display[-1].role != Role.ASSISTANT
        or display[-2].role != Role.USER
    ):
        return turn.ask(PICK_ITEM)
    request = display[-2].text
    ids = ordered_ids(display[-1].text) if pending else turn.state.ordered
    identity = select_id(ids, ordinal)
    if not identity or not (
        LIST.fullmatch(request)
        or DUE.fullmatch(request)
        or reports_for(request)
        or propose(request, turn.state.day)[0]
        or planning_candidate(request)
        or plan
    ):
        return turn.ask(PICK_ITEM)
    if pending:
        command = active[-2].text
        original = item_intent(command, list(display))
        intent = item_intent(command, list(display), selected_id=identity)
        if (
            original
            and original.question == PICK_ITEM
            and intent
            and intent.status
            and intent.targets == (identity,)
            and intent.action == "update"
        ):
            return replace(turn, update=intent)
        return turn.ask(
            "Which change should I make? Please give the item and action together."
        )
    return replace(turn, item_id=identity)


def prepare(text: str, history: Sequence[Message], now: datetime) -> Turn:
    """No inference here. Never acquire tools or reuse a URL through a follow-up."""
    fresh = _RESET.sub("", text.strip())
    reset = fresh != text.strip()
    state = WorkingContext.from_turns(() if reset else history, now=now)
    day = now.date()
    plan, prior_limits = _prior_plan(state)
    turn = Turn(state, fresh, prior_limits=prior_limits)
    active = state.active
    prior = [m.text for m in active if m.role == Role.USER]
    last = prior[-1] if prior else ""
    body = _normal(fresh)
    short = _CORRECTION.sub("", body)
    answer = active[-1].text if active and active[-1].role == Role.ASSISTANT else ""
    blocked = any(restricted(m.text) for m in history if m.role == Role.USER)
    goal, inline = propose(fresh, day, active)
    if blocked and (
        goal
        or planning_candidate(fresh)
        or _WHEN.fullmatch(short)
        or ORDINAL.fullmatch(short)
        or _COUNT.fullmatch(short)
    ):
        return turn.ask(
            "Earlier instructions restrict access. Which sources may I use?"
        )
    if (
        (goal and goal.urls)
        or "://" in fresh
        or "using the same links" in fresh.lower()
    ):
        return replace(turn, goal=goal, inline=inline)
    if pick := ORDINAL.fullmatch(short):
        return _pick(turn, pick[1], plan)
    if goal and not _COUNT.fullmatch(short):
        return replace(turn, goal=goal, inline=inline)
    when = _WHEN.fullmatch(short)
    if when and short.lower().startswith("plan "):
        return replace(turn, goal=_shift(Objective("plan", day), day, when[1]))
    if not last:
        if when:
            return turn.ask("What would you like me to plan or review?")
        return replace(turn, goal=goal, candidate=planning_candidate(fresh))
    if restricted(fresh) or blocked:
        return replace(turn, goal=goal)
    previous, _ = propose(last, day)
    repeat = _REPEAT.fullmatch(short)
    reports = reports_for(last)
    if reports and (repeat or when and when[1].lower() != "this week"):
        if when and any(
            r not in ("morning_brief", "reminder_preview") for r in reports
        ):
            return turn.ask("That report is for today. Would you like today's report?")
        target = _period(day, when[1]) if when else day
        return replace(turn, reports=tuple(reports), report_day=target.isoformat())
    if previous and previous.kind == "portfolio" and repeat:
        return replace(turn, goal=previous)
    if (
        previous
        and previous.kind == "portfolio"
        and short.lower()
        in ("projects only", "only projects", "just the projects", "just projects")
    ):
        return replace(turn, goal=replace(previous, projects_only=True))
    if answer == DATE_QUESTION and when and when[1].lower() != "tomorrow":
        return replace(turn, goal=_shift(Objective("plan", day), day, when[1]))
    if not plan:
        if when and not short.lower().startswith("move "):
            return turn.ask("What would you like me to plan or review?")
        return replace(turn, goal=goal, candidate=planning_candidate(fresh))
    turn = replace(turn, revises_plan=True)
    selection = ()
    if move := _MOVE_ONE.fullmatch(short):
        if pick := ORDINAL.fullmatch(move[1]):
            item = select_id(state.ordered, pick[1])
            if not item or "**Suggested plan**" not in answer:
                return turn.ask("Which session in the plan should I move?")
            selection = (item,)
            when = _WHEN.fullmatch(move[2])
        elif when and ORDINAL.fullmatch(_normal(last)) and len(active) >= 3:
            ids = ordered_ids(active[-3].text)
            selected = select_id(ids, ORDINAL.fullmatch(_normal(last))[1])
            if not selected or "**Suggested plan**" not in active[-3].text:
                return turn.ask("Which session in the plan should I move?")
            selection = (selected,)
    if not when and not POSSIBLE_ACTION.search(fresh):
        clauses = re.split(r"[.!?]\s+", short)
        if len(clauses) == 2 and possible_revision(clauses[0]):
            when = _WHEN.fullmatch(clauses[1])
    limit = _contextual_limit(fresh, plan, day)
    count = _COUNT.fullmatch(short)
    revision = possible_revision(fresh)
    if not (repeat or when or limit or count or revision):
        return replace(turn, goal=goal, candidate=planning_candidate(fresh))
    if plan.urls:
        return turn.ask(
            "Should I reuse the same links? Please confirm before I read them again."
        )
    if when:
        shifted = _shift(plan, day, when[1])
        if short.lower().startswith("move "):
            if not selection and (
                not state.ordered or "**Suggested plan**" not in answer
            ):
                return turn.ask("Which plan or session should I move?")
            selection = selection or state.ordered
            shifted = replace(shifted, selected_ids=selection, sessions=len(selection))
        return replace(turn, goal=shifted)
    if limit:
        if limit.count is not None and limit.count > MAX_SESSIONS:
            return turn.ask(SESSION_QUESTION)
        if limit.period in ("today", "tomorrow") and plan.days == 1:
            plan = _shift(plan, day, limit.period)
            if short != body:
                plan = replace(plan, sessions=min(limit.count, MAX_SESSIONS))
        if limit.period == "duration":
            target = "tomorrow" if limit.window.endswith("tomorrow") else "today"
            plan = replace(_shift(plan, day, target), explicit_sessions=False)
        return replace(turn, goal=plan, inline=limit)
    if count:
        amount = number(count[1])
        if amount > MAX_SESSIONS:
            return turn.ask(SESSION_QUESTION)
        period = _scope(plan, day)
        # An explicit correction or answer replaces earlier availability.
        # A plain request for a bigger plan still respects an earlier cap.
        correcting = (
            short != body
            or "instead" in body.lower()
            or (state.question and "how many" in state.question.lower())
        )
        if correcting or not goal or goal.clarification:
            inline = Limit(period, amount)
        return replace(
            turn,
            goal=replace(plan, sessions=amount, explicit_sessions=True),
            inline=inline,
        )
    if repeat:
        return replace(turn, goal=plan)
    if POSSIBLE_ACTION.search(fresh):
        return turn
    return replace(turn, goal=plan, revision=True)


def read_selection(executor, identity: str):
    """Re-read the selected ID. Never echo an assistant-supplied title or status."""
    from .coordinator import DelegatedResult
    from .verification import literal

    args = {"action": "get", "id": identity}
    result = executor.execute(ToolCall("selected_item", "item_store", json.dumps(args)))
    content = "I couldn't verify that item. Please refresh the list."
    try:
        row = json.loads(result.content)
        if (
            result.success
            and result.metadata.get("_verified_item_source")
            and not result.metadata.get("injection_flagged")
            and not result.metadata.get("outcome_unknown")
            and row["id"] == identity
        ):
            title = literal(row["title"][:150])
            due = f" · due {row['due_date']}" if row.get("due_date") else ""
            content = f"{title} [{identity}] · {row['status']}{due}"
    except (TypeError, KeyError, ValueError):
        result.success = False
    return DelegatedResult(
        content=content, tool_results=[result], turns=1, metadata={"delegation": []}
    )
