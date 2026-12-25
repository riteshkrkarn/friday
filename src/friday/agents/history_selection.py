"""Select complete exchanges for focused questions within one Chat run."""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from dataclasses import replace

from friday.agents.context_sources import POSSIBLE_ACTION
from friday.agents.evidence import excerpts
from friday.agents.working_context import (
    ITEM_ID,
    WorkingContext,
    retained_answer_details,
)
from friday.core.types import Message, Role
from friday.engine._base import estimate_prompt_tokens

_FOCUSED = re.compile(
    r"^\s*(?:please\s+)?(?:what|which|where|who|when|how|why|explain|describe)\b",
    re.I,
)
_BROAD = re.compile(
    r"\b(?:all|each|every|everything|entire|whole|recap|throughout|across|"
    r"summar\w+|compar\w+|timeline|chronolog\w+|from the beginning|"
    r"first|second|third|fourth|fifth|sixth|seventh|eighth|ninth|tenth|last|"
    r"\d+(?:st|nd|rd|th)|(?:previous|earlier) (?:answer|reply|response)|"
    r"(?:turn|message) #?\d+)\b|https?://",
    re.I,
)
_STOP = set(
    "what which where when will would could should does have with from this that "
    "they their them were about earlier agreed please current latest here before "
    "after conversation chat answer reply previous explain describe exact again "
    "said tell give details using specified order format".split()
)
_RESUME = re.compile(
    r"^\s*(?:back to|returning to|about|as for|regarding|on the subject of)\b", re.I
)
_FOLLOW_UP = re.compile(r"^\s*(?:he|she|they|it|that|this|yes|no)\b", re.I)
_CHANGE = re.compile(
    r"\b(?:closed|blocked|unavailable|delayed|moved|switched|cancelled|canceled|"
    r"fell through|sold out|taking over|covering for|no longer|make that|"
    r"can['’]t|won['’]t|is out|is off|it is(?=[.!]?$))\b",
    re.I,
)
_GENERIC = set(
    "also another could different during first help into just like more other "
    "over some still such than then there these those very while work your".split()
)
IMPORTANT_USER_CONTEXT = re.compile(
    r"\b(?:never|always|must|should|not|no|don't|avoid|except|unless|only|important|"
    r"remember|prefer|please|deadline|due|timezone|actually|instead|correction|"
    r"changed|replace|meant|scratch|cancel|ignore|disregard|wrong|updated|"
    r"forget|exclude|limit|prohibit\w*|from now on|going forward|"
    r"respond|reply|format|answer in|use|now|revised|agreed|decided|approved|"
    r"confirmed|restrict|require|without|cannot|declined|draft|permission)\b|[\d\"'’]",
    re.I,
)


def _terms(text: str) -> set[str]:
    return set(re.findall(r"[^\W_]{4,}", text.casefold())) - _STOP


def _linked_updates(
    prior: list[Message],
    matches: set[int],
    hits: dict[str, list[int]],
    user_terms: list[set[str]],
    query: set[str],
) -> set[int]:
    """Find later user statements about a detail from a direct match.

    A user can revise a plan by naming its old location, owner or other detail
    without repeating the topic in the question. Only direct matches seed
    links, so unrelated words in the update cannot pull in another thread.
    """
    linked = Counter()
    for word, rows in hits.items():
        # Ignore background vocabulary shared across many topics.
        if (
            word in query
            or word in _GENERIC
            or not 2 <= len(rows) <= len(user_terms) // 4
        ):
            continue
        seen_match = False
        for i in rows:
            if i in matches:
                seen_match = True
            elif seen_match and word in user_terms[i]:
                linked[i] += 1

    keep = set()
    for i, shared in linked.items():
        text = prior[2 * i].text.strip()
        resume = _RESUME.match(text)
        if not resume and text.endswith("?") and not re.search(r"[.!]\s", text):
            continue
        follow_up = _FOLLOW_UP.match(text)
        # A single incidental overlap needs a cue that the plan is being
        # revisited. Two independent details can identify it without a cue.
        if shared < 2 and not (resume or follow_up or _CHANGE.search(text)):
            continue
        keep.add(i)
        # Retain the antecedent of a pronoun and the reply to a resumed topic.
        if follow_up:
            keep.add(i - 1)
        if resume:
            keep.add(i + 1)
    return keep


def _ranges(numbers: list[int]) -> str:
    """Describe omitted spans using the history tool's original numbering."""
    spans = []
    start = end = numbers[0]
    for number in numbers[1:]:
        if number != end + 1:
            spans.append(f"{start}-{end}")
            start = number
        end = number
    return ", ".join([*spans, f"{start}-{end}"])


_RELOCATION = re.compile(
    r"(?:^|[.!]\s+)(?:the )?(?P<old>[\w-]+(?: [\w-]+){0,3}) "
    r"(?:is|will be|has been) (?:closed|unavailable|blocked|fenced off|sold out)[.!] "
    r"(?P<directive>(?:let['’]s |we['’]ll )?meet )?"
    r"(?P<new>(?:under|at|by|beside|outside|inside|near|in) [\w-]+(?: [\w-]+){0,5})"
    r"(?(directive)| it is)[.!]?\s*$",
    re.I,
)
_MEETING_FIELD = re.compile(
    r"^[ \t]*(?:[-*] )?\**(?:where|meeting (?:point|place)|location)"
    r"\**:\**[ \t]*(?P<spot>[\w-]+(?: [\w-]+){1,7})"
    r"(?: \((?P<note>[^()\d\r\n]{1,100})\))?\.?(?=[ \t]*\r?$)",
    re.I | re.M,
)


def reconcile_meeting_place(question: str, prior: list[Message], answer: str) -> str:
    """Resolve a contradictory location field using the user's own directions.

    Require an exact earlier meeting instruction, a unique explicit relocation
    and the replacement already in the same field. Never rewrite free prose.
    """
    if not re.search(r"\bwhere\b.*\bmeet(?:ing)?\b", question, re.I):
        return answer
    fields = list(_MEETING_FIELD.finditer(answer))
    if len(fields) != 1 or not fields[0]["note"]:
        return answer
    field = fields[0]
    spot = field["spot"].casefold()
    users = [m.text for m in prior if m.role == Role.USER]
    moves = [(i, m) for i, t in enumerate(users) if (m := _RELOCATION.search(t))]
    if len(moves) != 1:
        return answer
    index, move = moves[0]
    old, new = move["old"].casefold(), move["new"]
    topic = _terms(question) - {"meet", "meeting", "time"}
    if (
        not spot.endswith(" " + old)
        or not re.search(rf"\b{re.escape(new)}\b", field["note"], re.I)
        or re.search(r"\b(?:not|never|except|avoid)\b", field["note"], re.I)
        or any(
            old in t.casefold()
            or new.casefold() in t.casefold()
            or (topic & _terms(t) and _CHANGE.search(t))
            for t in users[index + 1 :]
        )
    ):
        return answer
    if not any(
        "meet " + spot in text.casefold() and topic & _terms(text)
        for text in users[:index]
    ):
        return answer
    return answer[: field.start("spot")] + new + "." + answer[field.end() :]


def focused_answers(messages, positions, question):
    """Extract passages only from recoverable, multi-line answers.

    Keep the exact source role and original number. Never select fragments
    for broad requests, writes, structured answers or ambiguous follow-ups.
    """
    if (
        not _FOCUSED.search(question)
        or _BROAD.search(question)
        or POSSIBLE_ACTION.search(question)
        or not _terms(question)
    ):
        return messages
    view = list(messages)
    for i, msg in enumerate(messages):
        position = positions.get(id(msg))
        if (
            not position
            or msg.role != Role.ASSISTANT
            or msg.tool_calls
            or msg.images
            or msg.name
            or msg.tool_call_id
            or len(msg.text) < 4096
            or "\n" not in msg.text
            or "```" in msg.text
            or not _terms(question).intersection(_terms(msg.text))
        ):
            continue
        body = excerpts(msg.text, question, 1800)
        if not body or not _terms(question).intersection(_terms(body)):
            continue
        details = retained_answer_details(msg.text)
        marker = (
            f"[Earlier assistant response truncated; original conversation message "
            f"{position} is available via conversation_history]"
        )
        text = "\n".join(filter(None, (marker, body, details)))
        if len(text) < len(msg.text) // 2:
            view[i] = replace(
                msg,
                content=text,
                metadata={**msg.metadata, "_history_index": position},
            )
    return view if any(a is not b for a, b in zip(view, messages)) else messages


def select_history(messages: list[Message], positions: dict[int, int]) -> list[Message]:
    """Return the original list unless a shorter, recoverable view is useful.

    Only plain, complete user/assistant pairs can be omitted. Tool exchanges,
    exemplars, attachments and nonstandard role order keep the normal path.
    This runs after session policy has seen the full conversation.
    """
    if (
        len(positions) < 12
        or len(messages) != len(positions) + 2
        or len(positions) % 2
        or messages[0].role != Role.SYSTEM
        or messages[-1].role != Role.USER
        or messages[-1].images
    ):
        return messages
    question = messages[-1].text
    if (
        not _FOCUSED.search(question)
        or _BROAD.search(question)
        or POSSIBLE_ACTION.search(question)
        or len(question) > 600
    ):
        return messages
    terms = _terms(question)
    if not terms:
        return messages
    prior = messages[1:-1]
    for n, msg in enumerate(prior, 1):
        if (
            positions.get(id(msg)) != n
            or msg.role != (Role.USER if n % 2 else Role.ASSISTANT)
            or msg.tool_calls
            or msg.tool_call_id
            or msg.images
            or msg.name
        ):
            return messages
    state = WorkingContext.from_turns(prior)
    if len(state.active) != len(prior):
        # Topic changes have their own working-context rules.
        return messages
    pinned = {state.objective, *state.constraints}
    pairs = len(prior) // 2
    keep = {0, pairs - 2, pairs - 1}
    hits = defaultdict(list)
    user_terms = []
    for i in range(pairs):
        user, answer = prior[2 * i : 2 * i + 2]
        if (
            2 * i + 1 in pinned
            or IMPORTANT_USER_CONTEXT.search(user.text)
            or ITEM_ID.search(answer.text)
            or "https://" in answer.text
            or "http://" in answer.text
            or "```" in answer.text
        ):
            keep.add(i)
        user_terms.append(_terms(user.text))
        for term in user_terms[-1] | _terms(answer.text):
            hits[term].append(i)
    # A word repeated throughout the session cannot identify a specific turn.
    matches = {i for term in terms if len(hits[term]) * 2 <= pairs for i in hits[term]}
    if not matches:
        return messages
    keep.update(matches)
    keep.update(_linked_updates(prior, matches, hits, user_terms, terms))
    # Adjacent replies can complete a reference or qualify a matched fact.
    for i in matches:
        keep.update((i - 1, i + 1))
    omitted = [n for n in range(1, len(prior) + 1) if (n - 1) // 2 not in keep]
    if not omitted:
        return messages
    notice = (
        f"\n\nEarlier conversation messages {_ranges(omitted)} were omitted. "
        "Numbers refer to the original conversation. Use conversation_history "
        "for missing evidence. This request is read-only. Do not change data."
    )
    # A few long exchanges can cost more than many short ones. Count role
    # overhead and the recovery notice, and keep small savings in context.
    # Aim to remove at least 10% of the history, bounded to 96–256 tokens.
    threshold = max(96, min(256, estimate_prompt_tokens(prior) // 10))
    saved = estimate_prompt_tokens([prior[n - 1] for n in omitted])
    if saved - (len(notice) + 3) // 4 < threshold:
        return messages
    system = replace(
        messages[0],
        content=messages[0].text + notice,
        metadata={**messages[0].metadata, "_read_only_context_notice": True},
    )
    retained = [msg for i, msg in enumerate(prior) if i // 2 in keep]
    return [system, *retained, messages[-1]]
