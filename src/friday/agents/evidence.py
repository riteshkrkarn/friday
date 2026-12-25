"""Bounded, verbatim evidence selection for recoverable text."""

from __future__ import annotations

import re

_SIGNAL = re.compile(
    r"\b(?:decision|confirmed|eligib\w*|deadline|due|approved|except|"
    r"cancel\w*|correction|revised|replaced|changed|instead|must|only|"
    r"never|no|not|cannot|failed|error|denied|status|reference)\b|"
    r"https?://|[\w.+-]+@[\w.-]+|\d",
    re.I,
)
_WORD = re.compile(r"[^\W_]{4,}")
_STOP = set(
    "what when where which with from there this that your them have please".split()
)


def excerpts(text: str, query: str, limit: int) -> str:
    """Select whole lines or small spans in source order, showing gaps.

    Repeated text is counted once. A long line with a late match gets its own
    window. Never construct facts by joining fragments from separate spans.
    """
    if len(text) <= limit:
        return text
    terms = set(_WORD.findall(query.casefold())) - _STOP
    chunks = []
    seen = set()
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        for start in range(0, len(line), 360):
            piece = line[start : start + 360]
            if piece in seen:
                continue
            seen.add(piece)
            matches = terms.intersection(_WORD.findall(piece.casefold()))
            score = 4 * len(matches) + 3 * bool(_SIGNAL.search(piece))
            chunks.append((score, piece))
    if not chunks:
        return ""
    selected = {}
    left = limit
    for i in sorted(
        range(len(chunks)),
        key=lambda i: (chunks[i][0], i in (0, len(chunks) - 1), i),
        reverse=True,
    ):
        score, piece = chunks[i]
        if selected and not score and i not in (0, len(chunks) - 1):
            continue
        cost = len(piece) + (7 if selected else 0)
        if cost <= left:
            selected[i] = piece
            left -= cost
        if left < 12:
            break
    return "\n[...]\n".join(selected[i] for i in sorted(selected))
