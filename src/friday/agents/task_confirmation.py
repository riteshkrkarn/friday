"""Finish simple task requests only after the built-in store confirms the write."""

from __future__ import annotations

import json
import re

from friday.core.types import ToolCall, ToolResult
from friday.tools.item_intent import ItemIntent
from friday.tools.item_store import ITEM_STATUSES, ITEM_TYPES, ItemStore
from friday.tools.item_tools import (
    explicit_single_task_status,
    explicit_title_only_task,
)


def task_request(text: str) -> tuple[str, str] | None:
    """Recognize an explicit quoted creation or one named task completion."""
    if len(text) > 200 or "\n" in text:
        return None
    if '"' in text or "“" in text:
        title = explicit_title_only_task(text)
        if title and re.fullmatch(r"[\w -]{1,100}", title):
            return "add", title
    elif re.match(r"^(?:please )?mark (?:the |my )?task ", text, re.I):
        change = explicit_single_task_status(text)
        if (
            change
            and change[1] == "done"
            and re.fullmatch(r"[\w -]{1,100}", change[0])
            and not re.search(r"\b(?:then|also|unless|if|except|not)\b", text, re.I)
        ):
            return "update", change[0]
    return None


def task_lookup(intent: ItemIntent | None, title: str) -> ToolCall | None:
    """Require agreement between the explicit command and the execution guard."""
    if (
        not intent
        or intent.question
        or intent.kind != "task"
        or intent.targets != (title,)
        or not intent.accepts("update", {"status": "done"})
        or re.search(r"\b[a-f0-9]{12}\b", title, re.I)
    ):
        return None
    args = {"action": "list", "title": title}
    return ToolCall("task_lookup", "item_store", json.dumps(args))


def lookup_outcome(title: str, result: ToolResult) -> tuple[str | None, str]:
    """Return a single candidate ID or a local explanation, never a write."""
    meta = result.metadata
    invalid = "I couldn't verify the task lookup. No changes were made."
    if (
        not result.success
        or result.tool_name != "item_store"
        or not meta.get("_verified_item_source")
        or not meta.get("exact_title_lookup")
        or meta.get("arguments") != {"action": "list", "title": title}
        or meta.get("outcome_unknown")
        or meta.get("recovered_receipt")
        or meta.get("injection_flagged")
    ):
        return None, invalid
    try:
        rows = json.loads(result.content)
    except (TypeError, ValueError):
        return None, invalid
    if not isinstance(rows, list) or any(
        not isinstance(row, dict)
        or not isinstance(row.get("id"), str)
        or not re.fullmatch(r"[a-f0-9]{12}", row["id"])
        or not isinstance(row.get("title"), str)
        or row["title"].casefold() != title.casefold()
        or row.get("item_type") not in ITEM_TYPES
        or row.get("status") not in ITEM_STATUSES
        for row in rows
    ):
        return None, invalid
    if not any(row["item_type"] == "task" for row in rows):
        return (
            None,
            "I couldn't find a task with that title. What is its exact title or ID?",
        )
    if len(rows) > 1:
        lines = ["More than one item has that title. Which task ID do you mean?"]
        for row in rows[:20]:
            due = row.get("due_date")
            suffix = (
                f", due {due}" if re.fullmatch(r"\d{4}-\d\d-\d\d", str(due)) else ""
            )
            lines.append(
                f"- `{row['id']}` — {row['item_type']}, {row['status']}{suffix}"
            )
        if len(rows) > 20:
            lines.append("More matches exist. Please provide the exact task ID.")
        return None, "\n".join(lines)
    row = rows[0]
    if row["status"] == "done":
        return None, "That task is already done. No changes were made."
    if row["status"] == "archived":
        return None, "That task is archived. No changes were made."
    if not isinstance(meta.get("task_version"), str) or not meta["task_version"]:
        return None, invalid
    return row["id"], ""


def complete_task(
    executor, offered, lookup: ToolResult, item_id: str
) -> tuple[str | None, ToolResult]:
    """Complete the single verified candidate, with no fallback on uncertainty."""
    version = lookup.metadata["task_version"]
    title = json.loads(lookup.content)[0]["title"]
    text = None

    def verify(result: ToolResult, key: str) -> bool:
        nonlocal text
        reply = confirmation(("update", title), [lookup, result])
        if reply is None or result.metadata.get("deduplicated"):
            return False
        payload = json.loads(result.content)
        with ItemStore(executor._request_journal_path or "") as store:
            if payload["id"] != item_id or not store.matches_completion(
                key, version, payload
            ):
                return False
        text = reply
        return True

    params = {"action": "update", "id": item_id, "status": "done"}
    call = ToolCall("local_completion", "item_store", json.dumps(params))
    result = executor.execute(
        call, offered=offered, completion_version=version, verify_write=verify
    )
    return text if result.success else None, result


def create_task(executor, offered, title: str) -> tuple[str | None, ToolResult]:
    """Issue one authorized add. An uncertain result ends the turn, too."""
    text = None

    def verify(result: ToolResult, key: str) -> bool:
        nonlocal text
        reply = confirmation(("add", title), [result])
        if reply is None or result.metadata.get("deduplicated"):
            return False
        with ItemStore(executor._request_journal_path or "") as store:
            if not store.matches_creation(key, json.loads(result.content)):
                return False
        text = reply
        return True

    params = {"action": "add", "item_type": "task", "title": title}
    call = ToolCall("local_task", "item_store", json.dumps(params))
    result = executor.execute(call, offered=offered, verify_write=verify)
    return text if result.success else None, result


def confirmation(request: tuple[str, str], results: list[ToolResult]) -> str | None:
    """Return no shortcut for partial, recovered, ambiguous or unrelated actions."""
    action, title = request
    if not results or len(results) > (1 if action == "add" else 2):
        return None
    for result in results:
        meta = result.metadata
        if (
            result.tool_name != "item_store"
            or not result.success
            or not meta.get("_verified_item_source")
            or not isinstance(meta.get("arguments"), dict)
            or meta.get("outcome_unknown")
            or meta.get("recovered_receipt")
            or meta.get("injection_flagged")
        ):
            return None
    if len(results) == 2 and results[0].metadata["arguments"].get("action") != "list":
        return None
    try:
        item = json.loads(results[-1].content)
    except (ValueError, TypeError):
        return None
    if (
        not isinstance(item, dict)
        or item.get("item_type") != "task"
        or not isinstance(item.get("id"), str)
        or not re.fullmatch(r"[a-f0-9]{12}", item["id"])
        or item.get("title") != title
    ):
        return None
    args = results[-1].metadata["arguments"]
    if action == "add":
        if (
            args.get("action") == "add"
            and args.get("title") == title
            and args.get("item_type", "task") == "task"
            and item.get("status") == "open"
            and not any(item.get(k) for k in ("due_date", "notes", "needs_update"))
        ):
            return f"Added {title}."
    elif (
        action == "update"
        and item.get("status") == "done"
        and args == {"action": "update", "id": item["id"], "status": "done"}
    ):
        return f"Marked `{title}` as done."
    return None
