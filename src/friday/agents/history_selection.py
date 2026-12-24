"""Select complete exchanges for focused questions within one Chat run."""

from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import replace

from friday.agents.context_sources import POSSIBLE_ACTION
from friday.agents.working_context import ITEM_ID, WorkingContext
from friday.core.types import Message, Role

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
IMPORTANT_USER_CONTEXT = re.compile(
    r"\b(?:never|always|must|should|not|no|don't|avoid|except|unless|only|important|"
    r"remember|prefer|please|deadline|due|timezone|actually|instead|correction|"
    r"changed|replace|meant|scratch|cancel|ignore|disregard|wrong|updated|"
    r"forget|exclude|limit|prohibit\w*|from now on|going forward|"
    r"respond|reply|format|answer in|use|now|revised)\b|[\d\"'’]",
    re.I,
)


def _terms(text: str) -> set[str]:
    return set(re.findall(r"[^\W_]{4,}", text.casefold())) - _STOP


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


def select_history(messages: list[Message], positions: dict[int, int]) -> list[Message]:
    """Return the original list unless a shorter, recoverable view is useful.

    Only plain, complete user/assistant pairs can be omitted. Tool exchanges,
    exemplars, attachments and nonstandard role order keep the normal path.
    This runs after session policy has seen the full conversation.
    """
    if (
        len(positions) < 16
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
        for term in terms & (_terms(user.text) | _terms(answer.text)):
            hits[term].append(i)
    # A word repeated throughout the session cannot identify a specific turn.
    matches = {i for rows in hits.values() if len(rows) * 2 <= pairs for i in rows}
    if not matches:
        return messages
    keep.update(matches)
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
    if sum(len(prior[n - 1].text) for n in omitted) < len(notice) + 1024:
        return messages
    system = replace(
        messages[0],
        content=messages[0].text + notice,
        metadata={**messages[0].metadata, "_read_only_context_notice": True},
    )
    retained = [msg for i, msg in enumerate(prior) if i // 2 in keep]
    return [system, *retained, messages[-1]]
