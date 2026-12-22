"""Combine bounded private reads with the verified planner and reply review."""

from __future__ import annotations

import json
import re
from datetime import datetime, timezone

from openjarvis.core.types import ToolCall
from openjarvis.tools.connected_search import (
    HEADING,
    ConnectedSearchTool,
    SearchResult,
    _conflict,
    answer_search,
    current_grants,
)
from openjarvis.tools.item_tools import ItemStoreTool

from .connected_intent import interpret, objective, private
from .coordinator import DelegatedResult, coordinate
from .replies import ReplyError, target
from .research import deadline_date
from .sources import Record

_CHANGED = "Source access changed. Check Data Sources and ask again."


def _draft(chosen, conflict, due, text):
    # Never transcribe private notes, quoted instructions or a task list into
    # outbound mail. Only explicit wording by the user may supply a commitment.
    wording = re.search(
        r'\b(?:saying|that says|with the words)\s+["“]([^"”\n]{1,1200})["”]',
        text,
        re.I,
    )
    if wording and not conflict:
        return wording[1]
    if conflict:
        return (
            "Hello,\n\nThanks for the update. I have conflicting information "
            "about the deadline. Could you confirm the current submission date "
            "before I finalize my plans?\n\nThank you!"
        )
    topic = re.sub(r"^(?:(?:Re|Fwd):\s*)+", "", chosen.subject, flags=re.I)
    closing = (
        f"Could you confirm that {due} is still the deadline?"
        if due
        else "Is there a particular deadline or next step I should plan for?"
    )
    return f"Hello,\n\nThanks for your message about {topic}. {closing}\n\nThank you!"


def _paired(hits, topic):
    """Recent results need not concern the same task, even if both have dates."""
    if len(hits) != 2 or hits[0]["source"] == hits[1]["source"]:
        return False
    titles = [
        set(re.findall(r"\w{4,}", hit["title"].casefold()))
        - {"update", "notes", "deadline", "meeting", "untitled", "submission"}
        for hit in hits
    ]
    return bool(
        titles[0] & titles[1]
        or (topic and all(topic.casefold() in h["excerpt"].casefold() for h in hits))
    )


def _connected_work(hits, paired, conflict, confirmed, today):
    if not hits:
        return ()
    if not paired:
        return tuple(
            Record(
                f"connected-{i}",
                f"Review {hit['title']} · source {i}",
                "source",
                "open",
                deadline_date(hit["excerpt"]) if confirmed else None,
            )
            for i, hit in enumerate(hits, 1)
        )
    dates = {deadline_date(h["excerpt"]) for h in hits} - {None}
    due = next(iter(dates)) if confirmed and len(dates) == 1 and not conflict else None
    refs = ", ".join(str(i) for i in range(1, len(hits) + 1))
    if conflict:
        title = f"Confirm the conflicting deadline in sources {refs}"
        due = today  # Suggest checking today, never commit to a disputed date.
    else:
        title = f"Review {hits[0]['title']} · sources {refs}"
    return (Record("connected-review", title, "source", "open", due),)


def run_workflow(agent, context, offered, generate):
    executor = agent._executor
    previous = executor._source_read_only
    executor._source_read_only = True
    try:
        return _run(agent, context, offered, generate)
    finally:
        executor._source_read_only = previous


def _run(agent, context, offered, generate):
    executor = agent._executor
    meta = context.metadata
    turn = meta["prepared_turn"]
    question = turn.text
    usage = dict(prompt_tokens=0, completion_tokens=0, total_tokens=0)
    calls = []
    steps = []
    parts = []
    grants = {}
    hits = []
    results = []
    issues = []
    reviews = meta["reply_reviews"]
    entry = offered.get("connected_search")
    binding = entry.tool if entry and type(entry.tool) is ConnectedSearchTool else None

    def stopped():
        return executor._cancel_event is not None and executor._cancel_event.is_set()

    def valid():
        return not stopped() and (
            not grants or current_grants(executor, binding, grants)
        )

    def finish(message, preview=None, partial=False):
        if not valid():
            if preview:
                reviews.discard(preview)
            message = "Request stopped." if stopped() else _CHANGED
            preview = None
            partial = True
        return DelegatedResult(
            content=HEADING + "\n\n" + message,
            tool_results=calls,
            turns=1,
            metadata={
                **usage,
                "private_sources": True,
                "delegation": steps,
                "reply_preview": preview,
                "incomplete": partial,
            },
        )

    select = (
        generate if meta.get("planning_interpreter") and not private(question) else None
    )
    request = interpret(meta["workflow"], question, select, usage)
    if not request:
        return finish(
            "Which sources and topic should I check? Say whether you want a plan, "
            "a reply for review, or both. I haven't opened anything."
        )
    plan = None
    if request.plan != "none":
        plan, extra = objective(request, turn, meta.get("planning_limits", ()), select)
        for key in usage:
            usage[key] += extra.get(key, 0)
        if not plan or plan.clarification:
            return finish(
                plan.clarification if plan else "How many sessions should I plan?"
            )

    # Separate calls preserve successful evidence if the other source fails.
    for source in request.sources:
        if not valid():
            return finish(_CHANGED)
        name = "Gmail" if source == "gmail" else "Notion"
        search = None
        if binding:
            call = ToolCall(
                "check_" + source,
                "connected_search",
                json.dumps({"source": source, "query": request.query}),
            )
            try:
                search = executor.execute(call, offered=offered)
            except Exception:
                search = None
        if search is not None:
            calls.append(search)
        if (
            type(search) is not SearchResult
            or not search.success
            or set(search.grants) != {source}
        ):
            issues.append(
                f"Couldn’t check {name}. Check access and sync in Data Sources."
            )
            continue
        grants.update(search.grants)
        if not valid():
            return finish(_CHANGED)
        results.append(search)
        hits.extend(search.hits)
        grant = grants[source]
        age = datetime.now(timezone.utc) - datetime.fromisoformat(grant["synced_at"])
        if not search.hits or grant.get("partial") or age.total_seconds() > 86400:
            issues.append(
                f"Confirm the {name} selection and sync before relying on it."
            )

    paired = _paired(hits, request.query)
    conflict = paired and _conflict(hits)
    if conflict:
        parts.append(
            "**Possible deadline conflict.** I left both dates unconfirmed. "
            "Ask the sender which one applies before committing."
        )
    elif hits:
        dates = {deadline_date(h["excerpt"]) for h in hits}
        if paired and len(dates) == 1 and None not in dates:
            parts.append(f"Both sources give **{dates.pop()}** as the deadline.")
        elif len(grants) == 2 and not paired and not issues:
            parts.append(
                "I found multiple possible matches. I kept their dates separate. "
                "Give me a shared topic to narrow the comparison."
            )
        else:
            parts.append(f"Found {len(hits)} matching records in the selected sources.")
    if issues:
        parts.append(" ".join(issues))

    if not valid():
        return finish(_CHANGED)
    if plan:
        item = offered.get("item_store")
        if not item or type(item.tool) is not ItemStoreTool:
            issues.append("Today is unavailable.")
            parts.append("I couldn’t verify your workload, so I left the plan open.")
        else:
            work = _connected_work(hits, paired, conflict, not issues, plan.day)
            result = coordinate(plan, executor, generate, connected_work=work)
            steps.extend(result.metadata["delegation"])
            calls.extend(result.tool_results)
            if result.metadata["incomplete"]:
                issues.append("Incomplete workload.")
            if issues:
                parts.append(
                    "**Partial review.** The plan uses only the available records."
                )
            parts.append(result.content)

    if not valid():
        return finish(_CHANGED)
    if results:
        evidence = answer_search(
            agent,
            question,
            results,
            usage,
            binding,
            summarize=False,
            flag_conflict=False,
        )
        if not evidence.startswith(HEADING):
            return finish(_CHANGED)
        parts.append("**Sources**" + evidence[len(HEADING) :])
    preview = None
    if request.reply:
        if issues:
            parts.append(
                "I held the reply until the missing or stale information is checked."
            )
        elif "gmail" not in grants:
            parts.append("Include the original email so I can verify the recipient.")
        else:
            mail = next(r for r in results if "gmail" in r.grants)
            options = []
            for hit in mail.hits:
                chosen = target(mail.envelopes[hit["link"]], grants["gmail"]["account"])
                if chosen:
                    body = _draft(
                        chosen, conflict, deadline_date(hit["excerpt"]), question
                    )
                    options.append((chosen, body))
            if options:
                try:
                    preview = reviews.offer(binding, grants, options)
                    parts.append(
                        "**Reply for review** · "
                        + (
                            "Choose the original email below. "
                            if len(options) > 1
                            else ""
                        )
                        + "Check the address and text before saving. Nothing was sent."
                    )
                except ReplyError as exc:
                    parts.append(str(exc))
            else:
                parts.append(
                    "I couldn’t verify a reply address. Check the original email."
                )
    return finish("\n\n".join(parts), preview, bool(issues))
