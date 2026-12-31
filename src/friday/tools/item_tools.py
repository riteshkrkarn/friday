"""Agent tool for managing Friday items in ItemStore."""

from __future__ import annotations

import json
import re
from typing import Any, Dict

from friday.core.registry import ToolRegistry
from friday.core.types import ToolResult
from friday.tools._stubs import BaseTool, ToolSpec
from friday.tools.daily import DAILY_ACTIONS, daily_report
from friday.tools.item_store import ITEM_STATUSES, ITEM_TYPES, ItemStore


_NEGATED_ITEM_ACTIONS = {
    "add": re.compile(
        r"\b(?:do\s+not|don['’]?t|never|must\s+not|should\s+not|not\s+to)\s+"
        r"(?:ever\s+)?(?:save|add|create|record)\b"
        r"(?!\s+(?:two|three|four|five|[2-5])\b)", re.IGNORECASE,
    ),
    "update": re.compile(
        r"\b(?:do\s+not|don['’]?t|never|must\s+not|should\s+not|not\s+to)\s+"
        r"(?:ever\s+)?(?:update|change|modify|mark|move)\b", re.IGNORECASE,
    ),
    "delete": re.compile(
        r"\b(?:do\s+not|don['’]?t|never|must\s+not|should\s+not|not\s+to)\s+"
        r"(?:ever\s+)?(?:delete|remove|erase)\b", re.IGNORECASE,
    ),
}
_QUOTED_TITLE = re.compile(r'''"([^"\n]{1,200})"|(?<!\w)'([^'\n]{1,200})'(?!\w)''')
_EXPLICIT_SINGLE_TASK = re.compile(
    r"^\s*(?:please\s+)?(?:"
    r"(?P<change>mark|complete|finish|reopen)\s+(?:(?:the\s+|my\s+)?task\s+)?"
    r"(?P<change_title>.+?)\s+(?:as\s+)?(?P<status>done|complete|completed|open|in progress)"
    r"|(?P<delete>delete|remove|erase)\s+(?:the\s+|my\s+)?task\s+(?P<delete_title>.+?)"
    r")[.!?]*\s*$", re.IGNORECASE,
)
_EXPLICIT_MULTI_TASK = re.compile(
    r"^\s*(?:please\s+)?(?:(?P<mark>mark)\s+(?:the\s+|my\s+)?tasks\s+"
    r"(?P<mark_ids>[a-f0-9]{12}(?:\s*(?:,|\band\b)\s*[a-f0-9]{12}){1,4})"
    r"\s+(?:as\s+)?(?P<status>done|open|in progress)"
    r"|(?P<delete>delete|remove)\s+(?:the\s+|my\s+)?tasks\s+"
    r"(?P<delete_ids>[a-f0-9]{12}(?:\s*(?:,|\band\b)\s*[a-f0-9]{12}){1,4}))"
    r"[.!?]*\s*$", re.IGNORECASE,
)
_EXPLICIT_MULTI_NAMED = re.compile(
    r'^\s*(?:please\s+)?mark\s+(?:the\s+|my\s+)?tasks\s+'
    r'(?P<names>"[^"\n]{1,100}"(?:\s*(?:,|\band\b)\s*"[^"\n]{1,100}"){1,4})'
    r'\s+(?:as\s+)?(?P<status>done|open|in progress)[.!?]*\s*$', re.IGNORECASE,
)
_EXPLICIT_TASK_CAPTURE = re.compile(
    r"^\s*(?:(?:please|can you|could you)\s+)?(?:create|add|save|record)\s+"
    r"(?:a\s+|my\s+)?task(?:\s+(?:called|named|titled))?(?:\s*[:,]\s*|\s+)"
    r'(?:"(?P<quoted>[^"\n]{1,100})"|“(?P<smart>[^”\n]{1,100})”|(?P<title>[\w -]{1,100}?))[.!?]*\s*$',
    re.IGNORECASE,
)


def explicit_title_only_task(text: str) -> str | None:
    """Recognize a simple task title without guessing at extra instructions."""
    capture = _EXPLICIT_TASK_CAPTURE.fullmatch(text)
    if not capture:
        return None
    if quoted := capture.group("quoted") or capture.group("smart"):
        return quoted.strip() or None
    title = capture.group("title").strip()
    if re.search(r"\b(?:and|or|due|deadline|tomorrow|today|next|at|on|by|before|after|"
                 r"with|from|about|instead|called|named|titled|if|unless|without|that|it|this|for me)\b",
                 title, re.IGNORECASE):
        return None
    return title


def explicit_single_task_status(text: str) -> tuple[str, str] | None:
    match = _EXPLICIT_SINGLE_TASK.fullmatch(text)
    if not match or not match.group("change"):
        return None
    title = match.group("change_title").strip()
    if (title.casefold() in {"it", "this", "that", "task", "my task", "the task", "item", "my item", "the item"}
            or re.search(r"\b(?:and|or)\b|[,\"']", title, re.IGNORECASE)):
        return None
    status = match.group("status").lower()
    return title, {"complete": "done", "completed": "done", "in progress": "in_progress"}.get(status, status)


def explicit_multi_task_request(text: str) -> tuple[str, set[str], str] | None:
    """Recognize only a complete, affirmative action on explicit task IDs."""
    match = _EXPLICIT_MULTI_TASK.fullmatch(text)
    if not match:
        return None
    ids_text = match.group("mark_ids") or match.group("delete_ids")
    ids = {value.lower() for value in re.findall(r"[a-f0-9]{12}", ids_text, re.I)}
    if len(ids) < 2:
        return None
    status = (match.group("status") or "").lower().replace(" ", "_")
    return ("update" if match.group("mark") else "delete", ids, status)


def explicit_multi_named_tasks(text: str) -> tuple[set[str], str] | None:
    match = _EXPLICIT_MULTI_NAMED.fullmatch(text)
    if not match:
        return None
    names = {name.strip().casefold() for name in re.findall(r'"([^"\n]+)"', match.group("names"))}
    if len(names) < 2 or "" in names:
        return None
    return names, match.group("status").lower().replace(" ", "_")


@ToolRegistry.register("item_store")
class ItemStoreTool(BaseTool):
    """Create, search, filter, update, and delete personal items."""

    tool_id = "item_store"

    def __init__(self, db_path: str = "") -> None:
        self._db_path = db_path

    @property
    def spec(self) -> ToolSpec:
        return ToolSpec(
            name="item_store",
            data_destinations=["today"],
            description=(
                "Manage tasks, projects, hackathons, achievements and deadlines "
                "in Today. Add, get, update, delete, list or search items, check "
                "upcoming deadlines, or list pending resume/portfolio updates. "
                "A clear request to save a title does not require a due date or "
                "notes. Never invent missing details. After a successful save, "
                "you may offer to add them. If another requested action needs "
                "an unknown deadline, ask for clarification rather than guessing. "
                "Saving an item does not schedule a reminder. Read morning_brief, "
                "reminder_preview, notifications, suggestions, reminder_activity "
                "or routine_suggestions for Today. Read hackathon_matches, "
                "possible_hackathons or new_hackathon_matches for local discovery "
                "results and alerts. Use web search for public research. "
                "These reports never deliver messages or activate rules."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "action": {
                        "type": "string",
                        "enum": [
                            "add",
                            "get",
                            "update",
                            "delete",
                            "list",
                            "upcoming",
                            "pending_updates",
                            *DAILY_ACTIONS,
                        ],
                        "description": "Operation to perform.",
                    },
                    "allow_duplicate": {
                        "type": "boolean",
                        "description": (
                            "Set true only when the user explicitly wants another "
                            "identical item in this same request."
                        ),
                    },
                    "id": {"type": "string", "description": "Item ID (for get/update/delete)."},
                    "title": {"type": "string", "description": "Item title."},
                    "item_type": {
                        "type": "string",
                        "enum": list(ITEM_TYPES),
                        "description": "Item category.",
                    },
                    "due_date": {
                        "type": "string",
                        "description": "Deadline or due date (YYYY-MM-DD or ISO string).",
                    },
                    "status": {
                        "type": "string",
                        "enum": list(ITEM_STATUSES),
                        "description": (
                            "For list, include the requested progress filter. "
                            "Use in_progress for started but unfinished work, "
                            "open for unstarted work, and done for finished work. "
                            "Omitting status returns every state."
                        ),
                    },
                    "needs_update": {
                        "type": "boolean",
                        "description": "Whether resume/portfolio still needs updating.",
                    },
                    "notes": {"type": "string", "description": "Additional notes."},
                    "query": {"type": "string", "description": "Text search query."},
                    "due_before": {"type": "string", "description": "Filter due_date <= value."},
                    "due_after": {"type": "string", "description": "Filter due_date >= value."},
                    "date": {"type": "string", "description": "Local report date YYYY-MM-DD"},
                    "within_days": {
                        "type": "integer",
                        "description": "Days ahead for upcoming deadlines (default 7).",
                    },
                    "limit": {"type": "integer", "description": "Max results (default 50)."},
                },
                "required": ["action"],
            },
        )

    def _ok(self, payload: Any) -> ToolResult:
        return ToolResult(
            tool_name=self.tool_id,
            content=json.dumps(payload),
            success=True,
        )

    def _err(self, message: str) -> ToolResult:
        return ToolResult(
            tool_name=self.tool_id,
            content=message,
            success=False,
        )

    def execute(self, **kwargs: Any) -> ToolResult:
        action = str(kwargs.get("action", "")).strip().lower()
        try:
            with ItemStore(self._db_path) as store:
                if action in DAILY_ACTIONS:
                    return self._ok(daily_report(store, action, kwargs))
                selection_text = kwargs.get("_selection_text")
                intent = kwargs.get("_item_intent")
                if intent and action in ("add", "update", "delete") and not intent.accepts(action, kwargs):
                    return ToolResult(self.tool_id, "The proposed action differs from the request.",
                                      success=False, metadata={"action_mismatch": True})
                if (action in _NEGATED_ITEM_ACTIONS and isinstance(selection_text, str)
                        and _NEGATED_ITEM_ACTIONS[action].search(selection_text)):
                    return ToolResult(
                        tool_name=self.tool_id,
                        content="The user's request negates this item action.",
                        success=False,
                        metadata={"action_negated": True},
                    )
                if action in ("add", "update", "delete") and isinstance(selection_text, str):
                    requested = explicit_title_only_task(selection_text)
                    if requested:
                        actual = str(kwargs.get("title", "")).strip()
                        supplied_extras = (kwargs.get("due_date") or kwargs.get("notes")
                                           or str(kwargs.get("status", "open")).lower() != "open"
                                           or str(kwargs.get("item_type", "task")).lower() != "task")
                        if (action != "add" or actual.casefold() != requested.casefold()
                                or supplied_extras or kwargs.get("needs_update")):
                            return ToolResult(
                                tool_name=self.tool_id, success=False,
                                content="The proposed task does not match the requested title or details.",
                                metadata={"action_mismatch": True},
                            )
                if action in ("update", "delete") and isinstance(selection_text, str):
                    store.lock_for_selection()
                    item_id = str(kwargs.get("id", "")).strip()
                    mentioned_ids = set(re.findall(
                        r"(?<![a-zA-Z0-9])[0-9a-f]{12}(?![a-zA-Z0-9])",
                        selection_text,
                        re.IGNORECASE,
                    ))
                    mentioned_ids = {value.lower() for value in mentioned_ids}
                    multiple = explicit_multi_task_request(selection_text)
                    if len(mentioned_ids) > 1:
                        if multiple is None:
                            return ToolResult(
                                tool_name=self.tool_id,
                                content="The request mentions multiple item IDs. Ask the user to select one.",
                                success=False,
                                metadata={"multiple_explicit_ids": True},
                            )
                        expected_action, expected_ids, expected_status = multiple
                        extra_changes = any(key in kwargs for key in
                                            ("title", "item_type", "due_date", "needs_update", "notes"))
                        if (item_id.lower() not in expected_ids or action != expected_action
                                or (action == "update" and
                                    (str(kwargs.get("status", "")).lower() != expected_status or extra_changes))):
                            return ToolResult(
                                tool_name=self.tool_id, success=False,
                                content="The proposed change does not match the requested tasks.",
                                metadata={"action_mismatch": True},
                            )
                    if len(mentioned_ids) == 1 and item_id.lower() not in mentioned_ids:
                        return ToolResult(
                            tool_name=self.tool_id,
                            content="The selected item ID does not match the user's request.",
                            success=False,
                            metadata={"selection_mismatch": True},
                        )
                    item = store.get_item(item_id)
                    if item and intent and not intent.match(item.id, item.title, item.item_type):
                        return ToolResult(self.tool_id, "The selected target differs from the request.",
                                          success=False, metadata={"title_mismatch": True})
                    named_group = explicit_multi_named_tasks(selection_text)
                    if item and named_group and not mentioned_ids:
                        titles, expected_status = named_group
                        extra_changes = any(key in kwargs for key in
                                            ("title", "item_type", "due_date", "needs_update", "notes"))
                        if (item.item_type != "task" or item.title.casefold() not in titles
                                or action != "update" or str(kwargs.get("status", "")).lower() != expected_status
                                or extra_changes):
                            return ToolResult(tool_name=self.tool_id, success=False,
                                              content="The proposed change does not match the requested tasks.",
                                              metadata={"action_mismatch": True})
                    if item and multiple and item.item_type != "task":
                        return ToolResult(tool_name=self.tool_id, success=False,
                                          content="The selected item is not a task.",
                                          metadata={"action_mismatch": True})
                    request_text = selection_text.split("\nReferenced item IDs: ", 1)[0]
                    explicit = _EXPLICIT_SINGLE_TASK.fullmatch(request_text)
                    if item and explicit and not intent:
                        title = (explicit.group("change_title") or explicit.group("delete_title")).strip()
                        # Leave multi-target and quoted syntax to their own
                        # guards; only interpret an unambiguous single title.
                        if (not mentioned_ids and not re.search(r"\b(?:and|or)\b|[,\"']", title, re.I)
                                and title.casefold() not in {"it", "this", "that"}
                                and (item.item_type != "task" or item.title.casefold() != title.casefold())):
                            return ToolResult(
                                tool_name=self.tool_id,
                                content="The selected task does not match the title in the request.",
                                success=False,
                                metadata={"title_mismatch": True},
                            )
                        if not re.search(r"\b(?:and|or)\b|[,\"']", title, re.I):
                            expected_action = "delete" if explicit.group("delete") else "update"
                            expected_status = {"complete": "done", "completed": "done",
                                               "in progress": "in_progress"}.get(
                                (explicit.group("status") or "").lower(),
                                (explicit.group("status") or "").lower(),
                            )
                            extra_changes = any(key in kwargs for key in
                                                ("title", "item_type", "due_date", "needs_update", "notes"))
                            if (action != expected_action or (action == "update" and
                                    (str(kwargs.get("status", "")).lower() != expected_status
                                     or extra_changes))):
                                return ToolResult(
                                    tool_name=self.tool_id,
                                    content="The proposed change does not match the requested task action.",
                                    success=False, metadata={"action_mismatch": True},
                                )
                    if not mentioned_ids and item:
                        quoted_titles = set()
                        for index, match in enumerate(_QUOTED_TITLE.finditer(selection_text)):
                            if index >= 20:
                                return ToolResult(
                                    tool_name=self.tool_id,
                                    content="Too many quoted references to select an item safely.",
                                    success=False,
                                    metadata={"multiple_named_items": True},
                                )
                            title = (match.group(1) or match.group(2)).strip()
                            if title and store.find_items_with_title(title, limit=1):
                                quoted_titles.add(title.casefold())
                        if len(quoted_titles) > 1 and named_group is None:
                            return ToolResult(
                                tool_name=self.tool_id,
                                content="The request mentions multiple saved item titles.",
                                success=False,
                                metadata={"multiple_named_items": True},
                            )
                        if quoted_titles and item.title.casefold() not in quoted_titles:
                            return ToolResult(
                                tool_name=self.tool_id,
                                content="The selected item does not match the quoted title.",
                                success=False,
                                metadata={"title_mismatch": True},
                            )
                    matches = store.find_items_with_title(item.title) if item else []
                    id_mentioned = bool(re.search(
                        rf"(?<![a-zA-Z0-9]){re.escape(item_id)}(?![a-zA-Z0-9])",
                        selection_text,
                        re.IGNORECASE,
                    )) if item_id else False
                    if len(matches) > 1 and not id_mentioned:
                        return ToolResult(
                            tool_name=self.tool_id,
                            content="Multiple items share this title. Ask the user to select an ID.",
                            success=False,
                            metadata={
                                "ambiguous_items": [
                                    {"id": match.id, "item_type": match.item_type,
                                     "status": match.status, "due_date": match.due_date}
                                    for match in matches[:20]
                                ],
                                "more_matches": len(matches) > 20,
                            },
                        )
                if action == "add":
                    item = store.add_item(
                        title=str(kwargs.get("title", "")),
                        item_type=str(kwargs.get("item_type", "task")),
                        due_date=kwargs.get("due_date"),
                        status=str(kwargs.get("status", "open")),
                        needs_update=kwargs.get("needs_update"),
                        notes=str(kwargs.get("notes", "")),
                        idempotency_key=kwargs.get("_item_create_key"),
                        legacy_idempotency_key=kwargs.get("_legacy_item_create_key"),
                        request_scope=kwargs.get("_item_request_scope"),
                        request_attempt=kwargs.get("_item_request_attempt"),
                    )
                    result = self._ok(item.to_dict())
                    if item._idempotency_reused:
                        result.metadata["deduplicated"] = True
                    return result

                if action == "get":
                    item_id = str(kwargs.get("id", "")).strip()
                    item = store.get_item(item_id)
                    if item is None:
                        return self._err(f"Item {item_id!r} not found")
                    return self._ok(item.to_dict())

                if action == "update":
                    item_id = str(kwargs.get("id", "")).strip()
                    update_kwargs: Dict[str, Any] = {}
                    for field in ("title", "item_type", "due_date", "status", "needs_update", "notes"):
                        if field in kwargs:
                            update_kwargs[field] = kwargs[field]
                    completion = kwargs.get("_completion")
                    if completion is not None:
                        # Selection, collision/ownership checks and the versioned
                        # write share the same BEGIN IMMEDIATE transaction.
                        key, version, scope, attempt = completion
                        if (
                            not isinstance(selection_text, str)
                            or not intent
                            or not item
                            or item.item_type != "task"
                            or item.status not in ("open", "in_progress")
                            or update_kwargs != {"status": "done"}
                            or not store.owns_chat_action(scope, attempt)
                        ):
                            return self._err("Cannot confirm the selected task.")
                        item = store.change_once(
                            item_id, update_kwargs, key=key, version=version
                        )
                    else:
                        item = store.update_item(item_id, **update_kwargs)
                    if item is None:
                        return self._err(f"Item {item_id!r} not found")
                    return self._ok(item.to_dict())

                if action == "delete":
                    item_id = str(kwargs.get("id", "")).strip()
                    if not store.delete_item(item_id):
                        return self._err(f"Item {item_id!r} not found")
                    result = self._ok({"deleted": item_id})
                    if intent and item:
                        result.metadata["deleted_target"] = (item.title, item.item_type)
                    return result

                if action == "list":
                    # A named completion must see the same title collisions as
                    # the locked update, even beyond the ordinary list limit.
                    # Do not search notes or return them to the model.
                    title = kwargs.get("title")
                    if (
                        title
                        and intent
                        and intent.kind == "task"
                        and intent.status == "done"
                        and intent.targets == (title,)
                        and set(kwargs)
                        <= {"action", "title", "_item_intent", "_selection_text"}
                    ):
                        matches = store.find_items_with_title(title)
                        result = self._ok(
                            [
                                {
                                    "id": row.id,
                                    "title": row.title,
                                    "item_type": row.item_type,
                                    "status": row.status,
                                    "due_date": row.due_date,
                                }
                                for row in matches
                            ]
                        )
                        result.metadata["exact_title_lookup"] = True
                        if len(matches) == 1:
                            result.metadata["task_version"] = matches[0].updated_at
                        return result
                    items = store.list_items(
                        item_type=kwargs.get("item_type"),
                        status=kwargs.get("status"),
                        due_before=kwargs.get("due_before"),
                        due_after=kwargs.get("due_after"),
                        needs_update=kwargs.get("needs_update"),
                        query=kwargs.get("query"),
                        limit=int(kwargs.get("limit", 50)),
                    )
                    return self._ok([i.to_dict() for i in items])

                if action == "upcoming":
                    days = int(kwargs.get("within_days", 7))
                    items = store.upcoming_deadlines(within_days=days)
                    return self._ok([i.to_dict() for i in items])

                if action == "pending_updates":
                    items = store.pending_updates()
                    return self._ok([i.to_dict() for i in items])

                return self._err(f"Unknown item_store action: {action!r}")
        except Exception as exc:
            return self._err(str(exc))
