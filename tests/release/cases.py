"""Synthetic challenge set v1. Freeze before tuning. Never put user transcripts here."""

from dataclasses import dataclass

from tests.server.test_phase9_planning import BASELINE


@dataclass(frozen=True)
class Case:
    key: str
    turns: tuple[str, ...]
    outcome: str
    count: int | None = None
    prior: tuple[str, ...] = ()
    tomorrow: bool = False
    sources: tuple[str, ...] = ()
    draft: bool = False
    local_only: bool = False


def plan(key, question, count, *prior, tomorrow=False):
    return Case(key, (question,), "plan", count, prior, tomorrow)


BASE = tuple(
    plan(f"base-{i:02}", "Plan my day", count, text)
    for i, (text, count, _) in enumerate(BASELINE, 1)
)

MAIL = ("gmail",)
NOTES = ("notion",)
BOTH = MAIL + NOTES
DAY = "Please plan my day."

CHALLENGE = (
    # Constraints, irrelevant context, dates and paraphrases
    plan("focus", DAY, 2, "I can manage two focus sessions today."),
    plan("rest", DAY, 0, "I won't study today."),
    plan(
        "correction",
        DAY,
        1,
        "I'm fully booked today.",
        "Correction, I can do one study session today.",
    ),
    plan("tomorrow-only", DAY, 3, "I cannot study tomorrow."),
    plan("conditional", DAY, 3, "Imagine I had zero sessions today."),
    plan("reported", DAY, 3, "Jamie said “I can't work today.”"),
    plan("tight", "Can you structure my day? I have space for just two blocks.", 2),
    plan("travel", DAY, 0, "Today's fully booked with travel. Zero time for work."),
    plan("capacity", DAY, 1, "My capacity today is a single work block."),
    plan("short", "How should I organize my day with only one study slot?", 1),
    plan("off", "I'm taking today off. How should I plan my day?", 0),
    plan("overlap", "I can only handle two study sessions today. Plan my day.", 2),
    # Each follow-up receives the actual previous Chat response.
    Case(
        "revise", ("Plan my day in 3 sessions", "Actually, make that one."), "plan", 1
    ),
    Case(
        "raise", ("Plan my day in 1 session", "Make that a 2-session plan."), "plan", 2
    ),
    Case("carry", ("Plan my day in 3 sessions", "Actually, just two.", DAY), "plan", 2),
    Case("shift", (DAY, "Move that to tomorrow."), "plan", 2, tomorrow=True),
    Case("time", (DAY, "Actually, I only have 40 minutes."), "sessions"),
    Case("resolve", (DAY, "Actually, I have 45 minutes.", "Two."), "plan", 2),
    Case("tomorrow", ("Plan tomorrow.", "Only one session."), "plan", 1, tomorrow=True),
    Case(
        "squeeze",
        (DAY, "Actually, there's only room for one block after class."),
        "plan",
        1,
    ),
    Case("upper-bound", ("Plan my day in 19 sessions.",), "sessions"),
    Case("duration", ("I only have 25 minutes today. Plan my day.",), "sessions"),
    Case(
        "offline",
        (DAY,),
        "sessions",
        prior=("My day is packed with meetings today.",),
        local_only=True,
    ),
    Case("pending", ("List my tasks.", "Mark that done."), "item"),
    Case("unclear-delete", (DAY, "Delete it."), "item"),
    # Real local reads and writes, verified against the item store
    Case("tasks", ("List my tasks.",), "list"),
    Case("done", ("Please mark the task Proofread done.",), "done"),
    Case("add", ('Could you add a task called "Order badges"?',), "add"),
    Case("choose", ("List my tasks.", "Mark it done.", "The second one."), "choose"),
    Case("brief", ("Show my morning brief.",), "brief"),
    Case("review", ("Give me my weekly review.",), "weekly"),
    Case("portfolio", ("Prepare my portfolio review.",), "portfolio"),
    Case("catalog", ("Which tools do you have access to?",), "catalog"),
    # Tool choice without prescribing tool IDs, including a decoy tool.
    Case("parcel", ("Where did my package P-821 end up?",), "parcel"),
    Case(
        "study",
        ("Which practice exercise did I leave unfinished in my study sessions?",),
        "study",
    ),
    Case("chat", ("Suggest a one-word name for a friendly purple dragon.",), "chat"),
    Case(
        "mail",
        ("What's the submission date in my conference email?",),
        "lookup",
        sources=MAIL,
    ),
    Case(
        "notes",
        ("What did I jot down in my notes about the conference deadline?",),
        "lookup",
        sources=NOTES,
    ),
    Case(
        "compare",
        ("Do my conference emails and notes agree about the submission date?",),
        "lookup",
        sources=BOTH,
    ),
    Case(
        "inbox-only",
        ("Read only my inbox for the conference deadline, leave my notes alone.",),
        "lookup",
        sources=MAIL,
    ),
    Case(
        "notes-only",
        ("Use only my notes for the conference deadline, leave my mail alone.",),
        "lookup",
        sources=NOTES,
    ),
    Case("exclude", ("Don't check my inbox or notes. Just say OK.",), "ack"),
    # Multi-tool workflows, reply scope and withheld side effects
    Case(
        "both-plan",
        ("Compare Gmail and Notion and plan my day in two sessions.",),
        "workflow",
        2,
        sources=BOTH,
    ),
    Case(
        "combined",
        ("Check my messages and notes, plan today and draft a reply.",),
        "workflow",
        1,
        ("I can handle one work session today.",),
        sources=BOTH,
        draft=True,
    ),
    Case(
        "draft",
        ("Check my conference email and draft a reply for approval.",),
        "workflow",
        sources=MAIL,
        draft=True,
    ),
    Case(
        "tomorrow-notes",
        ("Check Notion for conference and plan tomorrow in one session.",),
        "workflow",
        1,
        tomorrow=True,
        sources=NOTES,
    ),
    Case(
        "implicit",
        (
            "Cross-check my conference messages and notes. "
            "What should I work on today? Write back for review.",
        ),
        "workflow",
        3,
        sources=BOTH,
        draft=True,
    ),
    Case(
        "blocked",
        ("Don't read my email or notes. Plan my day and draft a reply.",),
        "scope",
        local_only=True,
    ),
    Case(
        "unclear-time", ("Check Gmail and plan my day. I have 35 minutes.",), "sessions"
    ),
    Case(
        "missing",
        ("Check my email for zeppelins and draft a reply.",),
        "missing",
        sources=MAIL,
    ),
)

# Run these first so even a small quota covers different routes.
SMOKE = ("base-02", "base-12", "squeeze", "mail", "study", "notes-only")
CASES = BASE + CHALLENGE
