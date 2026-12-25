# Modified by the Friday project from OpenJarvis. See NOTICE and LICENSE.
"""Route handlers for the OpenAI-compatible API server."""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import math
import os
import re
import threading
import time
import uuid
import weakref
from collections import Counter
from dataclasses import replace
from datetime import datetime
from typing import Any

from fastapi import APIRouter, BackgroundTasks, HTTPException, Request
from fastapi.responses import StreamingResponse

from friday.core.chat_latency import measure
from friday.engine.credit_budget import BUDGETED, PUBLIC_PREFIXES
from friday.core.paths import get_config_dir
from friday.core.types import Message, Role, ToolCall
from friday.engine.multi import fallback_router as _fallback_router
from friday.engine.recovery import retry_after, status_for
from friday.server.model_capabilities import is_embed_only_model
from friday.server.models import (
    ChatCompletionChunk,
    ChatCompletionRequest,
    ChatCompletionResponse,
    Choice,
    ChoiceMessage,
    ComplexityInfo,
    DeltaMessage,
    ModelListResponse,
    ModelObject,
    StreamChoice,
    ToolOutcome,
    UsageInfo,
)


router = APIRouter()
_AGENT_STREAM_TIMEOUT_SECONDS = 120.0
_UNRESOLVED_ITEM_REFERENCE = re.compile(
    r"^\s*(?:please\s+)?(?:mark|set|update|delete|remove)\s+"
    r"(?:it|this|that)(?:\s+(?:item|task|project|hackathon|achievement))?"
    r"(?:\s+(?:as\s+)?(?:done|complete|completed|open))?[.!?]?\s*$",
    re.IGNORECASE,
)
_BARE_DEADLINE_REMINDER = re.compile(
    r"^\s*(?:please\s+)?remind\s+me\s+before\s+(?:the|its)\s+deadline[.!?]*\s*$",
    re.IGNORECASE,
)
_BARE_TASK_CAPTURE = re.compile(
    r"^\s*(?:(?:please|can you|could you)\s+)?(?:save|add|create|record)\s+"
    r"(?:(?:my|a|the)\s+)?task(?:\s+(?:called|named|titled))?[:,.!?]*\s*$", re.IGNORECASE,
)
_BARE_GENERIC_ITEM = re.compile(
    r"^\s*(?:please\s+)?(?:mark|set|update|change|delete|remove)\s+"
    r"(?:my|the)\s+(?:item|task|project|hackathon|achievement)"
    r"(?:\s+(?:as\s+)?(?:done|complete|completed|open))?[.!?]*\s*$", re.IGNORECASE,
)
_RELATIVE_DATE_REFERENCE = re.compile(
    r"\b(?:today|tomorrow|tonight|yesterday|"
    r"(?:this|next|last)\s+(?:week|month|year)|"
    r"(?:this|next|last|on|by)\s+(?:monday|tuesday|wednesday|thursday|friday|saturday|sunday)|"
    r"in\s+(?:\d+|one|two|three|four|five|six|seven|a)\s+(?:day|days|week|weeks))\b",
    re.IGNORECASE,
)
_AGENT_ERROR_MESSAGE = (
    "The request failed. An action may already have completed or may still "
    "finish. Check your results before retrying to avoid duplicates."
)
_AGENT_CONTEXT_LIMIT_MESSAGE = (
    "The conversation or request exceeds the model's context limit. "
    "Shorten the request or start a new conversation with the essential context. "
    "Some actions may already have completed or may still finish. "
    "Check your results before retrying to avoid duplicates."
)


def _rate_limit_response(exc, detail):
    delay = retry_after(exc)
    headers = None
    if delay is not None and math.isfinite(delay):
        headers = {"Retry-After": str(max(1, math.ceil(delay)))}
    return HTTPException(status_code=429, detail=detail, headers=headers)


def _agent_error_message(exc: Exception) -> str:
    """Explain recognized context limits without exposing provider error details."""
    if status_for(exc) == 429:
        delay = retry_after(exc)
        if delay is None and hasattr(exc, "retry_seconds"):
            return "This request exceeds the configured token budget. Reduce the output limit or shorten the input."
        if delay is not None and math.isfinite(delay):
            return f"Model rate limit reached. Try again in {max(1, math.ceil(delay))} seconds."
        return "Model rate limit reached. Wait before retrying this request."
    if status_for(exc) in (401, 403):
        return "The model provider denied access. Check the API key and model permissions."
    if getattr(exc, "is_context_length_error", False) is True:
        return _AGENT_CONTEXT_LIMIT_MESSAGE
    status = getattr(exc, "status_code", None) or getattr(
        getattr(exc, "response", None), "status_code", None,
    )
    if status in (400, 413):
        from friday.engine._base import looks_like_context_length_error

        if looks_like_context_length_error(str(exc)):
            return _AGENT_CONTEXT_LIMIT_MESSAGE
    return _AGENT_ERROR_MESSAGE


def _to_messages(chat_messages) -> list[Message]:
    """Convert Pydantic ChatMessage objects to core Message objects."""
    messages = []
    for m in chat_messages:
        role = Role(m.role) if m.role in {r.value for r in Role} else Role.USER
        messages.append(
            Message(
                role=role,
                content=m.content or "",
                name=m.name,
                metadata=(
                    {"timestamp_ms": m.timestamp_ms}
                    if getattr(m, "timestamp_ms", None) is not None else {}
                ),
                tool_calls=[
                    ToolCall(
                        id=tool_call.get("id", ""),
                        name=tool_call.get("function", {}).get("name", ""),
                        arguments=tool_call.get("function", {}).get("arguments", "{}"),
                    )
                    for tool_call in (m.tool_calls or [])
                ]
                or None,
                tool_call_id=m.tool_call_id,
            )
        )
    return messages


_ITEM_REQUEST = re.compile(r"\b(?:items?|tasks?|projects?|hackathons?|achievements?)\b", re.I)
_ITEM_CREATE_CLAIM = re.compile(
    r"(?:^\s*(?:saved|created|added)(?:\s+successfully)?[.!]?\s*$"
    r"|\b(?:i(?:'ve| have)?|we(?:'ve| have)?)\s+"
    r"(?:successfully\s+)?(?:saved|created|added)\s+"
    r"(?:it|that|this|(?:your|the|a|an|this)\s+"
    r"(?:item|task|project|hackathon|achievement))\b"
    r"|\b(?:your|the|this)\s+(?:item|task|project|hackathon|achievement)\s+"
    r"(?:has been|was|is)\s+(?:successfully\s+)?(?:saved|created|added)\b)",
    re.I,
)
_ITEM_UPDATE_CLAIM = re.compile(
    r"(?:^\s*(?:updated|changed)(?:\s+successfully)?[.!]?\s*$"
    r"|\b(?:i(?:'ve| have)?|we(?:'ve| have)?)\s+(?:successfully\s+)?"
    r"(?:updated|changed)\s+(?:it|that|this|(?:your|the|a|this)\s+"
    r"(?:item|task|project|hackathon|achievement))\b"
    r"|\b(?:your|the|this)\s+(?:item|task|project|hackathon|achievement)\s+"
    r"(?:has been|was|is)\s+(?:successfully\s+)?(?:updated|changed)\b)",
    re.I,
)
_ITEM_DELETE_CLAIM = re.compile(
    r"(?:^\s*(?:deleted|removed)(?:\s+successfully)?[.!]?\s*$"
    r"|\b(?:i(?:'ve| have)?|we(?:'ve| have)?)\s+(?:successfully\s+)?"
    r"(?:deleted|removed)\s+(?:it|that|this|(?:your|the|a|this)\s+"
    r"(?:item|task|project|hackathon|achievement))\b"
    r"|\b(?:your|the|this)\s+(?:item|task|project|hackathon|achievement)\s+"
    r"(?:has been|was|is)\s+(?:successfully\s+)?(?:deleted|removed)\b)",
    re.I,
)
_REMINDER_REQUEST = re.compile(r"\b(?:remind|reminder)s?\b", re.I)
_REMINDER_CLAIM = re.compile(
    r"(?:\b(?:i(?:'ve| have)?|we(?:'ve| have)?)\s+"
    r"(?:successfully\s+)?(?:set|scheduled|created|added)\s+"
    r"(?:(?:a|the|your|this)\s+)?reminder\b"
    r"|\b(?:the|your|a|this)\s+reminder\s+(?:is|was|has been)\s+"
    r"(?:successfully\s+)?(?:set|scheduled|created|added)\b"
    r"|\bi(?:'ll| will)\s+remind\s+you\b)",
    re.I,
)
_GENERIC_COMPLETION = re.compile(
    r"^\s*(?:done|all set|completed|finished|it(?:'s| is) done|that(?:'s| is) done)[.!]?\s*$",
    re.I,
)
_COUNTED_ITEM_REQUEST = re.compile(
    r"\b(?:save|add|create|record)\s+(?:(?:exactly|my|the)\s+)?"
    r"(two|three|four|five|both|2|3|4|5)\s+"
    r"(?:(?:identical|matching|new|separate|different)\s+){0,3}"
    r"(items|tasks|projects|hackathons|achievements)\b",
    re.I,
)
_COUNTED_COMPLETION = re.compile(
    r"(?:^\s*(?:done|all set|completed|finished)[.!]?(?:\s|$)"
    r"|\b(?:saved|created|added)\s+(?:(?:both|all|the|your|two|three|four|five|2|3|4|5)\s+){0,3}"
    r"(?:items|tasks|projects|hackathons|achievements|them)\b)",
    re.I,
)
_COUNTED_UNCERTAIN_INTENT = re.compile(
    r"\b(?:not|never|avoid|without|no|don't|dont|how|instructions|example|simulate)\b", re.I
)
_ITEM_ACTION_INTENTS = (
    (re.compile(r"\b(?:save|add|create|record)\b", re.I), "add", "saved", "creation"),
    (re.compile(r"\b(?:update|change|mark|move|complete|finish|reopen)\b", re.I), "update", "updated", "update"),
    (re.compile(r"\b(?:delete|remove|erase)\b", re.I), "delete", "deleted", "deletion"),
)
_DIRECT_ACTION_REQUEST = re.compile(
    r"^\s*(?:friday\s*[,!:]\s*)?(?:please\s+|(?:can|could|would) you\s+|"
    r"(?:can|could|would) you please\s+)?"
    r"(?:save|add|create|record|update|change|mark|move|complete|finish|reopen|delete|remove|erase)\b",
    re.I,
)
_DIRECT_REMINDER_REQUEST = re.compile(
    r"^\s*(?:friday\s*[,!:]\s*)?(?:please\s+|(?:can|could|would) you\s+|"
    r"(?:can|could|would) you please\s+)?(?:remind\s+me|set\s+(?:a\s+)?reminder)\b",
    re.I,
)
_DIRECT_INFORMATIONAL_ARTIFACT = re.compile(
    r"\b(?:item|task|project|hackathon|achievement)\s+"
    r"(?:plan|description|idea|template|example|list|summary|proposal|outline|report)\b",
    re.I,
)


def _unavailable_direct_action(input_text: str) -> str:
    """Respond to clear action requests when this chat has no server tools."""
    if _DIRECT_REMINDER_REQUEST.search(input_text):
        return (
            "I cannot schedule a reminder from this chat because no action tools are available. "
            "No reminder was scheduled."
        )
    if (_ITEM_REQUEST.search(input_text) and _DIRECT_ACTION_REQUEST.search(input_text)
            and not _DIRECT_INFORMATIONAL_ARTIFACT.search(input_text)):
        return (
            "I cannot change your items from this chat because no item tools are available. "
            "No item was saved or changed. You can manage items in Today."
        )
    return ""


def _stream_unavailable_action(
    model: str, content: str, *, skill_preview: str | None = None,
) -> StreamingResponse:
    """Return an OpenAI-compatible stream without invoking the model."""
    chunk_id = f"chatcmpl-{uuid.uuid4().hex[:12]}"

    async def generate():
        for delta, finish in (
            (DeltaMessage(role="assistant"), None),
            (DeltaMessage(content=content), None),
            (DeltaMessage(), "stop"),
        ):
            chunk = ChatCompletionChunk(
                id=chunk_id, model=model, choices=[StreamChoice(delta=delta, finish_reason=finish)]
            )
            if skill_preview and delta.content:
                data = chunk.model_dump(mode="json")
                data["skill_preview"] = skill_preview
                yield f"data: {json.dumps(data)}\n\n"
            else:
                yield f"data: {chunk.model_dump_json()}\n\n"
        yield "data: [DONE]\n\n"

    return StreamingResponse(generate(), media_type="text/event-stream")


def _item_write_reported(tool_results, action: str) -> bool:
    return any(
        item.success and not item.metadata.get("outcome_unknown")
        and item.tool_name == "item_store" and item.metadata.get("_verified_item_source")
        and isinstance(item.metadata.get("arguments"), dict)
        and str(item.metadata["arguments"].get("action", "")).strip().lower() == action
        for item in tool_results
    )


def _successful_item_receipts(tool_results) -> list[str]:
    """Describe verified item writes without exposing arbitrary tool output."""
    receipts = []
    for item in tool_results:
        args = item.metadata.get("arguments")
        if (not item.success or item.metadata.get("outcome_unknown")
                or item.tool_name != "item_store" or not item.metadata.get("_verified_item_source")
                or not isinstance(args, dict)):
            continue
        action = str(args.get("action", "")).strip().lower()
        if action not in {"add", "update", "delete"}:
            continue
        try:
            payload = json.loads(item.content)
        except (TypeError, ValueError):
            continue
        if not isinstance(payload, dict):
            continue
        item_id = payload.get("deleted" if action == "delete" else "id")
        if not isinstance(item_id, str) or not re.fullmatch(r"[a-fA-F0-9]{12}", item_id):
            continue
        if action == "add" and item.metadata.get("deduplicated"):
            description = "reused a previous save for"
        else:
            description = {"add": "saved", "update": "updated", "delete": "deleted"}[action]
        receipts.append(f"- {description.capitalize()} item `{item_id}`.")
    return receipts


def _historical_action_summary(receipts) -> str:
    if not receipts:
        return ""
    lines = [f"- {action.capitalize()} item `{item_id}`" +
             (f" (status then: {status})" if status else "") + "."
             for action, item_id, status in receipts]
    return ("\n\nConfirmed actions from the earlier attempt (current state may have changed):\n"
            + "\n".join(lines))


def _current_action_summary(results) -> str:
    receipts = _successful_item_receipts(results)
    return "\n\nThe item store reported these results:\n" + "\n".join(receipts) if receipts else ""


def _count_confirmed_creations(tool_results, item_type: str) -> int:
    ids = set()
    for result in tool_results:
        args = result.metadata.get("arguments")
        if (not result.success or result.metadata.get("outcome_unknown")
                or result.tool_name != "item_store" or not result.metadata.get("_verified_item_source")
                or not isinstance(args, dict)
                or str(args.get("action", "")).strip().lower() != "add"):
            continue
        try:
            payload = json.loads(result.content)
        except (TypeError, ValueError):
            continue
        if not isinstance(payload, dict):
            continue
        item_id = payload.get("id")
        if (isinstance(item_id, str) and re.fullmatch(r"[a-fA-F0-9]{12}", item_id)
                and (item_type == "item" or payload.get("item_type") == item_type)):
            ids.add(item_id.lower())
    return len(ids)


def _research_excerpts(tool_results) -> str:
    """Render bounded external results as inert, explicitly unverified text."""
    excerpts = []
    for item in tool_results:
        if (item.tool_name != "web_search" or not item.success
                or not item.metadata.get("_verified_web_source")
                or item.metadata.get("outcome_unknown")
                or item.metadata.get("injection_flagged") or item.metadata.get("_taint") or not item.content):
            continue
        content = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", "", item.content)
        excerpt = content[:1200].strip()
        if not excerpt:
            continue
        if len(content) > 1200:
            excerpt += "\n[Excerpt truncated]"
        query = (item.metadata.get("arguments") or {}).get("query")
        if isinstance(query, str) and re.fullmatch(r"https?://[A-Za-z0-9.:-]+(?:/[\w./-]*)?", query):
            excerpt = "Source: " + query[:240] + "\n" + excerpt
        excerpts.append("\n".join("    " + line for line in excerpt.splitlines()))
        if len(excerpts) == 2:
            break
    return "\n\n".join(excerpts)


def _exact_history_value(result, input_text: str) -> str | None:
    """Preserve literal simple codes when a verified history excerpt supplies them."""
    question = re.fullmatch(
        r"\s*what\s+(?:was|is)\s+(?:the\s+)?(?:exact\s+)?(?P<label>[\w -]{2,80}?)"
        r"(?:\s+in\s+(?:your|the)\s+(?:earlier|previous)\s+(?:answer|response))?[.!?]*\s*",
        input_text, re.IGNORECASE,
    )
    if not question:
        return None
    label = question.group("label").strip()
    if not re.search(r"\b(?:token|code|identifier)\b", label, re.IGNORECASE):
        return None
    values = set()
    for item in result.tool_results:
        args = item.metadata.get("arguments")
        if (not item.success or item.tool_name != "conversation_history"
                or not item.metadata.get("_verified_conversation_source")
                or not isinstance(args, dict) or str(args.get("query", "")).strip().casefold() != label.casefold()):
            continue
        pattern = (r"\b" + re.escape(label) + r"\s*(?:is|was|:|=)\s*[`\"']?"
                   r"([A-Za-z0-9](?:[A-Za-z0-9_-]{0,98}[A-Za-z0-9])?)"
                   r"(?![A-Za-z0-9_/-]|\.[A-Za-z0-9])")
        content = item.content or ""
        for match in re.finditer(pattern, content, re.IGNORECASE):
            value = match.group(1)
            prefix = content[max(0, match.start() - 40):match.start()]
            if (value.casefold() in {"not", "no", "none", "unknown", "missing", "invalid", "expired", "unavailable"}
                    or re.search(r"\b(?:not|never|avoid|invalid|incorrect|example|fake)\b", prefix, re.I)
                    or not (any(char.isdigit() for char in value) or "-" in value or "_" in value
                            or (len(value) >= 4 and value.isupper()))):
                continue
            values.add(value)
    if len(values) == 1:
        value = next(iter(values))
        if value not in (result.content or ""):
            return f"The {label} in the earlier conversation was `{value}`."
    elif 1 < len(values) <= 5:
        formatted = ", ".join(f"`{value}`" for value in sorted(values))
        return f"I found different values for {label} in earlier messages: {formatted}. Please check which applies."
    return None


def _report_item_outcome(intent, results) -> str:
    """Reconcile the command with store results regardless of the model's phrasing."""
    if (
        len(results) == 1
        and len(intent.targets) == 1
        and results[0].metadata.get("_verified_item_source")
        and results[0].metadata.get("exact_title_lookup")
    ):
        from friday.agents.task_confirmation import lookup_outcome

        _, explanation = lookup_outcome(intent.targets[0], results[0])
        if explanation:
            return explanation
    confirmed = {}
    for result in results:
        meta = result.metadata
        if (not result.success or result.tool_name != "item_store" or meta.get("outcome_unknown")
                or not meta.get("_verified_item_source")
                or meta.get("arguments", {}).get("action") != intent.action):
            continue
        try:
            data = json.loads(result.content)
            if intent.action == "delete":
                item_id = data["deleted"]
                title, kind = meta["deleted_target"]
            else:
                if intent.status and data.get("status") != intent.status:
                    continue
                if intent.due and data.get("due_date") != intent.due:
                    continue
                item_id, title, kind = data["id"], data["title"], data["item_type"]
            target = intent.match(item_id, title, kind)
            if target and re.fullmatch(r"[a-f0-9]{12}", item_id, re.I):
                # Keep titles as literal text even if they contain Markdown or newlines.
                label = re.sub(r"[\x00-\x1f\x7f`]", " ", title)[:150].strip()
                confirmed[target] = f"`{label}` (`{item_id}`)"
        except (TypeError, ValueError, KeyError, AttributeError):
            continue
    expected = {target.casefold() for target in intent.targets}
    if confirmed.keys() == expected:
        items = ", ".join(confirmed.values())
        if intent.action == "delete":
            noun = intent.kind or "item"
            if len(confirmed) > 1:
                noun += "s"
            return f"I deleted your {noun} {items}."
        if intent.due:
            return f"Set the due date for {items} to {intent.due}."
        if intent.status == "done" and len(confirmed) > 1:
            return f"Done. I completed these {len(confirmed)} items.\n\n" + "\n".join(
                f"- {item}" for item in confirmed.values()
            )
        return f"Marked {items} as {intent.status.replace('_', ' ')}."
    if len(expected) > 1:
        return (f"I could confirm {len(confirmed)} of {len(expected)} requested task changes. "
                "Please check the remaining items." + _current_action_summary(results))
    verb = "deleted" if intent.action == "delete" else "updated"
    return f"I could not confirm that the item was {verb} as requested. Please check its title or ID."


@measure("validation")
def _verified_agent_content(result, input_text: str = "", *, intent=None, unresolved=0) -> str:
    """Do not relay an unverified success claim after a tool reports failure."""
    from friday.agents.specialists.coordinator import DelegatedResult

    if isinstance(result, DelegatedResult) and not unresolved:
        return result.content
    failures = [item for item in result.tool_results if not item.success]
    if (getattr(result, "metadata", None) or {}).get("daily_reports") and not unresolved:
        return result.content
    if (getattr(result, "metadata", None) or {}).get("missing_source"):
        message = result.content + _current_action_summary(result.tool_results)
        excerpts = _research_excerpts(result.tool_results)
        if excerpts:
            message += "\n\nCompleted web lookups (unverified source content):\n\n" + excerpts
        return message
    if unresolved and not failures:
        message = (f"I could not verify {unresolved} earlier action(s). Check the affected service "
                   "before starting a new request. I haven't repeated those actions.")
        excerpts = _research_excerpts(result.tool_results)
        if excerpts:
            message += "\n\nCompleted web lookups (unverified source content):\n\n" + excerpts
        return message + _current_action_summary(result.tool_results)
    metadata = getattr(result, "metadata", None) or {}
    if metadata.get("max_turns_exceeded") or metadata.get("output_truncated"):
        message = (result.content if metadata.get("output_truncated")
                   else "I reached the step limit before completing the request.")
        if failures:
            message += " One or more tool calls also failed or had an uncertain outcome."
        receipts = _successful_item_receipts([
            item for item in result.tool_results if item.metadata.get("_verified_item_source")
        ])
        if receipts:
            message += "\n\nThe item store reported these results:\n" + "\n".join(receipts)
        excerpts = _research_excerpts(result.tool_results)
        if excerpts:
            message += "\n\nExcerpts from completed web lookups (unverified source content):\n\n" + excerpts
        if result.tool_results or not metadata.get("output_truncated"):
            message += "\n\nCheck completed actions before continuing."
        return message
    if not failures:
        if intent and not intent.question:
            return _report_item_outcome(intent, result.tool_results)
        from friday.tools.item_tools import (
            explicit_multi_named_tasks, explicit_multi_task_request, explicit_single_task_status,
            explicit_title_only_task,
        )

        multi = explicit_multi_task_request(input_text)
        claims_completion = (_GENERIC_COMPLETION.match(result.content or "") or
                             re.search(r"\b(?:updated|changed|marked|completed|deleted|removed)\b",
                                       result.content or "", re.I))
        if multi and claims_completion:
            action, expected_ids, status = multi
            confirmed = set()
            for item in result.tool_results:
                args = item.metadata.get("arguments")
                if (not item.success or item.metadata.get("outcome_unknown")
                        or item.tool_name != "item_store" or not item.metadata.get("_verified_item_source")
                        or not isinstance(args, dict)
                        or args.get("action") != action
                        or (action == "update" and args.get("status") != status)):
                    continue
                try:
                    payload = json.loads(item.content)
                    result_id = payload.get("deleted" if action == "delete" else "id")
                    if (isinstance(result_id, str) and result_id.lower() in expected_ids
                            and (action != "update" or payload.get("status") == status)):
                        confirmed.add(result_id.lower())
                except (TypeError, ValueError, AttributeError):
                    continue
            if confirmed != expected_ids:
                return (f"I could confirm {len(confirmed)} of {len(expected_ids)} requested task changes. "
                        "Please check your tasks before retrying.")
        named_group = explicit_multi_named_tasks(input_text)
        if named_group and claims_completion:
            expected_titles, status = named_group
            confirmed_titles = set()
            for item in result.tool_results:
                args = item.metadata.get("arguments")
                if (not item.success or item.metadata.get("outcome_unknown")
                        or item.tool_name != "item_store" or not item.metadata.get("_verified_item_source")
                        or not isinstance(args, dict)
                        or args.get("action") != "update" or args.get("status") != status):
                    continue
                try:
                    payload = json.loads(item.content)
                    title = payload.get("title")
                    if (payload.get("item_type") == "task" and payload.get("status") == status
                            and isinstance(title, str)
                            and title.casefold() in expected_titles):
                        confirmed_titles.add(title.casefold())
                except (TypeError, ValueError, AttributeError):
                    continue
            if confirmed_titles != expected_titles:
                return (f"I could confirm {len(confirmed_titles)} of {len(expected_titles)} requested task changes. "
                        "Please check your tasks before retrying.")
        counted = None if _COUNTED_UNCERTAIN_INTENT.search(input_text) else _COUNTED_ITEM_REQUEST.search(input_text)
        if counted and (_COUNTED_COMPLETION.search(result.content or "")
                        or _ITEM_CREATE_CLAIM.search(result.content or "")):
            count_text, plural = (value.lower() for value in counted.groups())
            requested = {"two": 2, "both": 2, "three": 3, "four": 4, "five": 5}.get(
                count_text, int(count_text) if count_text.isdigit() else 0
            )
            confirmed = _count_confirmed_creations(result.tool_results, plural[:-1])
            if confirmed != requested:
                noun = plural[:-1] if confirmed == 1 else plural
                message = f"I could confirm {confirmed} {noun} created; you requested {requested}."
                receipts = _successful_item_receipts(result.tool_results)
                if receipts:
                    message += "\n\nThe item store reported these results:\n" + "\n".join(receipts)
                return message + " Please check your items before retrying."
        generic_completion = bool(_GENERIC_COMPLETION.match(result.content or ""))
        named_status = explicit_single_task_status(input_text)
        if (named_status and (generic_completion or _ITEM_UPDATE_CLAIM.search(result.content or "")
                              or re.search(r"\b(?:marked|completed|updated|changed)\b", result.content or "", re.I))):
            title, status = named_status
            verified = False
            for item in result.tool_results:
                args = item.metadata.get("arguments")
                if (not item.success or item.metadata.get("outcome_unknown")
                        or not item.metadata.get("_verified_item_source") or item.tool_name != "item_store"
                        or not isinstance(args, dict) or args.get("action") != "update"):
                    continue
                try:
                    payload = json.loads(item.content)
                    if (payload.get("item_type") == "task" and payload.get("status") == status
                            and str(payload.get("title", "")).casefold() == title.casefold()):
                        verified = True
                        break
                except (TypeError, ValueError, AttributeError):
                    continue
            if not verified:
                message = "I could not confirm the requested task and status were updated."
                receipts = _successful_item_receipts(result.tool_results)
                if receipts:
                    message += "\n\nThe item store reported these results:\n" + "\n".join(receipts)
                return message + " Please check your tasks before retrying."
        if _REMINDER_REQUEST.search(input_text) and (
            _REMINDER_CLAIM.search(result.content or "") or generic_completion
        ):
            item_created = _item_write_reported(result.tool_results, "add")
            prefix = "An item was saved, but " if item_created else ""
            return (
                prefix + "I could not confirm that a reminder was scheduled. "
                "Please check your reminders."
            )
        if _ITEM_REQUEST.search(input_text):
            if generic_completion:
                for intent, action, verb, label in _ITEM_ACTION_INTENTS:
                    if intent.search(input_text) and not _item_write_reported(result.tool_results, action):
                        return (
                            f"I could not confirm that the item was {verb}: no successful "
                            f"item {label} was reported. Check your items before retrying."
                        )
            for claim, action, verb, label in (
                (_ITEM_CREATE_CLAIM, "add", "saved", "creation"),
                (_ITEM_UPDATE_CLAIM, "update", "updated", "update"),
                (_ITEM_DELETE_CLAIM, "delete", "deleted", "deletion"),
            ):
                if not claim.search(result.content or ""):
                    continue
                verified = _item_write_reported(result.tool_results, action)
                if not verified:
                    return (
                        f"I could not confirm that the item was {verb}: no successful "
                        f"item {label} was reported. Check your items before retrying."
                    )
        title = explicit_title_only_task(input_text)
        if title and not _item_write_reported(result.tool_results, "add"):
            return "I could not confirm that the item was saved. Please check your tasks before retrying."
        if (title
                and not ("?" in (result.content or "") and re.search(
                    r"\b(?:deadline|due date|notes|details)\b", result.content or "", re.I))):
            for item in result.tool_results:
                args = item.metadata.get("arguments")
                if (not item.success or item.metadata.get("outcome_unknown")
                        or item.metadata.get("recovered_receipt") or item.tool_name != "item_store"
                        or not item.metadata.get("_verified_item_source")
                        or not isinstance(args, dict) or args.get("action") != "add"
                        or str(args.get("title", "")).strip().casefold() != title.casefold()):
                    continue
                try:
                    payload = json.loads(item.content)
                    if (payload.get("item_type") == "task" and not payload.get("due_date")
                            and not payload.get("notes")):
                        return (result.content or "Task saved.") + "\n\nWould you like to add a deadline or notes?"
                except (TypeError, ValueError, AttributeError):
                    pass
        return _exact_history_value(result, input_text) or result.content

    names = sorted({item.tool_name or "unknown tool" for item in failures})
    from friday.skills.integrations import ReadFailure

    if (not unresolved and len(result.tool_results) == 1 and failures
            and type(failures[0]) is ReadFailure):
        return failures[0].content
    successful = sum(1 for item in result.tool_results if item.success)
    if not successful and all(t.metadata.get("tool_unavailable") for t in failures):
        return (
            "I don't have access to the tool needed for that request. "
            "Ask what tools are available to check the current setup."
        )
    if not successful and all(t.metadata.get("invalid_tool_input") for t in failures):
        return "I couldn't match the details to the tool's inputs. Nothing ran."
    message = (
        "I could not confirm that the request completed successfully. "
        f"A tool reported a problem: {', '.join(names)}."
    )
    if any(item.metadata.get("retry_blocked") for item in failures):
        message += " Some tools were not run on retry because their earlier outcomes could not be verified."
    if any(item.metadata.get("selection_mismatch") for item in failures):
        message += " The item ID selected by the assistant did not match your request, so that item was not changed."
    if any(item.metadata.get("multiple_explicit_ids") for item in failures):
        message += " Your request contains multiple item IDs. Please specify one item ID per change."
    if any(item.metadata.get("action_negated") for item in failures):
        message += " Your request says not to perform that action, so it was not performed."
    if any(item.metadata.get("title_mismatch") for item in failures):
        message += " The selected item did not match the title in your request, so it was not changed."
    if any(item.metadata.get("action_mismatch") for item in failures):
        message += " The proposed change did not match your requested action, so it was not made."
    if any(item.metadata.get("prior_constraint") for item in failures):
        message += " An earlier instruction prohibited that item change; please clarify before proceeding."
    if any(item.metadata.get("context_read_only") for item in failures):
        message += " This answer used shortened history, so no action was taken. Send a separate action request with the needed details."
    if any(item.metadata.get("source_read_only") for item in failures):
        message += " I blocked a change because you only asked me to read or compare sources."
    if any(item.metadata.get("multiple_named_items") for item in failures):
        message += " Your request references multiple saved item titles. Please specify one item ID per change."
    # Report known input errors without exposing arbitrary provider or tool
    # exception text, which may include credentials or untrusted content.
    safe_item_errors = {
        "Item title must not be empty": "Item title must not be empty",
        "Due date must be a date in YYYY-MM-DD format": "Due date must be a date in YYYY-MM-DD format",
        "Due date must be a valid date in YYYY-MM-DD format": "Due date must be a valid date in YYYY-MM-DD format",
        "Idempotency key has already been used for different item data": (
            "Item details differ from the earlier attempt"
        ),
        "New item creation is not allowed during a retry": (
            "A new item was not created during the retry; check your items before sending a new request"
        ),
    }
    reasons = sorted({
        safe_item_errors[item.content] for item in failures
        if item.tool_name == "item_store" and item.content in safe_item_errors
    })
    if reasons:
        message += " " + " ".join(f"{reason}." for reason in reasons)
    ambiguous = next(
        (item.metadata.get("ambiguous_items") for item in failures
         if item.metadata.get("ambiguous_items")),
        None,
    )
    if ambiguous:
        message += "\n\nMore than one item has that title. Which ID do you mean?\n"
        message += "\n".join(
            f"- `{item['id']}` — {item['item_type']}, {item['status']}"
            + (f", due {item['due_date']}" if item.get("due_date") else "")
            for item in ambiguous
        )
        if any(item.metadata.get("more_matches") for item in failures):
            message += "\nMore matches exist; please refine your request."
    receipts = _successful_item_receipts(result.tool_results)
    if receipts:
        message += "\n\nThe item store reported these results:\n" + "\n".join(receipts)
    if successful:
        message += (
            " Other tool calls succeeded, but I cannot confirm whether they "
            "resolved the problem or completed the whole request."
        )
    # Preserve a small amount of completed research when another step fails.
    # Render external text as an indented code block so it cannot become
    # Markdown links, images or HTML in the chat UI. Never repeat flagged or
    # unknown tool output as an apparently reliable finding.
    excerpts = _research_excerpts(result.tool_results)
    if excerpts:
        message += "\n\nExcerpts from completed web lookups (unverified source content):\n\n"
        message += excerpts
    return message + ("\n\n" if excerpts else " ") + (
        "Please check the results before retrying; some actions may already have completed."
    )


def _direct_messages(req, app_config):
    from friday.engine.vaaya_privacy import mark_public

    messages = _ensure_identity_prompt(_to_messages(req.messages), app_config)
    if question := getattr(req, "_public_question", ""):
        return mark_public(messages, question)
    return messages


def _ensure_identity_prompt(messages: list[Message], app_config) -> list[Message]:
    """Return one leading system message, adding identity when needed.

    The desktop UI's chat backend posts only user/assistant turns to
    ``/v1/chat/completions`` (see ``frontend/.../Chat/InputArea.tsx``), so
    nothing grounds the model's identity. Without a system prompt the model
    answers from its training identity (e.g. "I'm Claude", "I am Qwen"),
    which is what #540 reported. The CLI paths inject this via
    ``SystemPromptBuilder`` / ``BaseAgent``; the engine-direct server paths
    did not. This mirrors the agent fallback in ``agents/_stubs.py``.

    If any caller-supplied message already carries a system role, the caller
    has supplied their own grounding and we do not add the server identity.
    All system messages are still folded into one leading entry because some
    chat templates reject multiple or mid-history system roles. Internally
    tagged memory context does not count as caller grounding.

    Resolution of the identity text: the config comes from ``app.state`` when
    wired, otherwise ``load_config()``; the prompt itself is assembled by
    ``SystemPromptBuilder`` from ``agent.default_system_prompt`` plus the
    persona files (SOUL.md/MEMORY.md/USER.md), matching
    ``_build_managed_system_prompt`` in ``agent_manager_routes.py``. Config
    resolution is wrapped so a broken/missing config degrades to "no
    injection" rather than crashing the endpoint, but the failure is logged
    (per REVIEW.md — never silently swallow).
    """

    def _is_caller_system_prompt(m: Message) -> bool:
        return m.role == Role.SYSTEM and not m.metadata.get("memory_context")

    system_messages = [message for message in messages if message.role == Role.SYSTEM]
    caller_supplied_system = any(
        _is_caller_system_prompt(message) for message in system_messages
    )
    identity_already_applied = any(
        message.metadata.get("friday_identity_prompt")
        for message in system_messages
    )

    prompt = ""
    if not caller_supplied_system and not identity_already_applied:
        try:
            cfg = app_config
            if cfg is None:
                from friday.core.config import load_config

                cfg = load_config()

            from friday.prompt.builder import SystemPromptBuilder

            builder = SystemPromptBuilder(
                agent_template=cfg.agent.default_system_prompt or "",
                memory_files_config=getattr(cfg, "memory_files", None),
                system_prompt_config=getattr(cfg, "system_prompt", None),
            )
            prompt = builder.build()
        except Exception:
            logging.getLogger("friday.server").debug(
                "Identity system prompt resolution failed; "
                "serving request without identity grounding",
                exc_info=True,
            )

    system_parts = []
    if prompt:
        system_parts.append(prompt)
    system_parts.extend(message.text for message in system_messages if message.text)
    non_system_messages = [
        message for message in messages if message.role != Role.SYSTEM
    ]

    if not system_parts:
        return non_system_messages

    if system_messages:
        first_system = system_messages[0]
        metadata = dict(first_system.metadata)
        if prompt:
            # Preserve the first system message's metadata while tagging the
            # server-built identity so BaseAgent does not build it a second
            # time if this normalized conversation later reaches agent code.
            metadata["friday_identity_prompt"] = True
        combined_system = replace(
            first_system,
            content="\n\n".join(system_parts),
            metadata=metadata,
        )
    else:
        combined_system = Message(
            role=Role.SYSTEM,
            content=prompt,
            metadata={"friday_identity_prompt": True},
        )

    return [combined_system, *non_system_messages]


@router.post("/v1/chat/completions")
async def chat_completions(request_body: ChatCompletionRequest, request: Request,
                           background_tasks: BackgroundTasks = None):
    """Handle chat completion requests (streaming and non-streaming)."""
    # Never replay excerpts from a prior answer, even on a different model,
    # after a disconnect or with an older client. Re-search under current grants.
    for previous in request_body.messages:
        if (previous.role == "assistant" and isinstance(previous.content, str)
                and previous.content.lstrip().startswith("**Connected sources**")):
            previous.content = "I searched connected sources. Recheck for follow-ups."
        if (previous.role == "assistant" and isinstance(previous.content, str)
                and previous.content.lstrip().startswith(
                    ("**GitHub skill**", "**GitHub preview**", "**Tool result**")
                )):
            previous.content = (
                "I used a skill. Check enabled tools for follow-ups."
            )
    engine = request.app.state.engine
    agent = getattr(request.app.state, "agent", None)
    model = request_body.model
    logger = logging.getLogger("friday.server")
    logger.info("--> [CHAT] Incoming request: model=%s stream=%s msgs=%d tools=%s",
                model, request_body.stream, len(request_body.messages), bool(request_body.tools))
    use_server_agent = (
        agent is not None
        and not request_body.tools
        and (not request_body.stream or bool(getattr(agent, "_tools", None)))
    )
    caller_supplied_system = any(m.role == "system" for m in request_body.messages)
    skills = getattr(request.app.state, "repository_skills", None)
    if (skills and not caller_supplied_system and not request_body.tools
            and request_body.messages and request_body.messages[-1].role == "user"
            and isinstance(request_body.messages[-1].content, str)):
        from friday.server.repository_skills import describe_review
        from friday.skills.sources.public_github import ReviewError, requested_repo

        url = requested_repo(request_body.messages[-1].content)
        if url:
            token = None
            try:
                view = await asyncio.to_thread(skills.preview, url)
                token = view["preview_id"]
                answer = describe_review(view)
            except ReviewError as exc:
                answer = f"**GitHub preview** · {exc}"
            if request_body.stream:
                return _stream_unavailable_action(model, answer, skill_preview=token)
            return ChatCompletionResponse(
                model=model, skill_preview=token, usage=UsageInfo(),
                choices=[
                    Choice(message=ChoiceMessage(role="assistant", content=answer))
                ],
            )
    from friday.agents.context_sources import needs_memory
    from friday.server.capabilities import capability_snapshot

    config = getattr(request.app.state, "config", None)
    snapshot = None
    if config is not None and not caller_supplied_system and not request_body.tools:
        snapshot = capability_snapshot(
            request.app, use_agent=use_server_agent,
            use_personal_memory=request_body.use_personal_memory,
        )
    planner = snapshot["specialists"].get("planner") if snapshot else None
    request_body._planning_interpreter = (
        planner is not None and request_body.allow_planning_model
        and getattr(config.server, "planning_interpreter", False) is True
    )
    turn = None
    reviews = getattr(request.app.state, "reply_reviews", None)
    if ((planner is not None or (reviews and snapshot)) and request_body.messages
            and request_body.messages[-1].role == "user"):
        from friday.agents.specialists.followups import prepare
        from friday.prompt.time_context import resolve_timezone

        _, zone = resolve_timezone(
            getattr(getattr(config, "system_prompt", None), "timezone", "")
        )
        now = datetime.now(zone)
        turns = _to_messages(request_body.messages)
        turn = prepare(turns[-1].text, turns[:-1], now)
        if reviews:
            from friday.agents.specialists.connected_intent import prepare_workflow

            request_body._workflow, turn = prepare_workflow(turn)
            if request_body._workflow:
                request_body._reply_reviews = reviews
        if not planner and not request_body._workflow:
            turn = None
        request_body._prepared_turn = turn
    combined_plan = bool(
        request_body._workflow and request_body._workflow.plan != "none"
    )
    candidate = bool(turn and (turn.handled or request_body._workflow))

    personal = getattr(request.app.state, "personal_memory", None)
    personal_note = ""
    planning_scope = None
    if (personal is not None and request_body.use_personal_memory and use_server_agent
            and not caller_supplied_system and request_body.messages
            and request_body.messages[-1].role == "user"):
        from friday.memory.capture import capture_turn, remember, turn_scope
        from friday.memory.controls import record_use
        from friday.memory.recall import for_chat

        scope = turn_scope(personal, request_body)
        text = request_body.messages[-1].content or ""
        capture_args = (personal, scope, text, request_body.conversation_id or "",
                        request_body.request_id)
        answer = await asyncio.to_thread(remember, *capture_args)
        if not answer and scope and not candidate and needs_memory(text):
            settings = request.app.state.config.memory
            evidence = await asyncio.to_thread(
                for_chat, personal, text, scope, limit=settings.context_top_k,
                budget=settings.context_max_tokens,
            )
            answer = evidence.answer
            if evidence.prompt and await asyncio.to_thread(
                record_use, personal, evidence.records, scope, request_body.request_id,
                request_body.conversation_id,
            ):
                personal_note = evidence.prompt
        elif not answer and scope:
            planning_scope = scope
        if answer:
            if request_body.stream:
                return _stream_unavailable_action(model, answer)
            return ChatCompletionResponse(
                model=model,
                choices=[Choice(message=ChoiceMessage(role="assistant", content=answer))],
                usage=UsageInfo(),
            )
        if (scope and background_tasks is not None and personal.options()["capture"]
                and not request_body._workflow and not (turn and turn.planning)):
            background_tasks.add_task(capture_turn, *capture_args)

    if (not request_body.tools and not caller_supplied_system
            and request_body.messages and request_body.messages[-1].role == "user"):
        try:
            from friday.learning.repetition import track_chat_request

            tracking = {}
            if db_path := getattr(request.app.state, "friday_items_path", ""):
                tracking["db_path"] = db_path
            if request_body.request_id:
                tracking.update(request_id=request_body.request_id,
                                conversation_id=request_body.conversation_id)
            await asyncio.to_thread(
                track_chat_request, request_body.messages[-1].content or "", **tracking
            )
        except Exception:
            logger.exception("Could not record repeated chat request")

    # Inject memory context into messages before dispatching
    memory_backend = getattr(request.app.state, "memory_backend", None)

    select_sources = use_server_agent and not caller_supplied_system and not request_body.tools
    if (
        config is not None
        and config.agent.context_from_memory
        and request_body.messages
        and (not select_sources or (
            not candidate and needs_memory(request_body.messages[-1].content or "")
        ))
    ):
        try:
            from friday.tools.storage.context import ContextConfig, inject_context

            memory_service = getattr(request.app.state, "memory_service", None)
            facts = memory_service.list_facts() if memory_service is not None and personal is None else []

            # Extract query from the last user message
            query_text = ""
            for m in reversed(request_body.messages):
                if m.role == "user" and m.content:
                    query_text = m.content
                    break

            if query_text:
                messages = _to_messages(request_body.messages)
                # Direct engine paths need the server identity folded into
                # memory here so adapters receive one leading system message.
                # Agent paths build that same identity in BaseAgent; injecting
                # it at both layers duplicates the prompt around memory.
                if not use_server_agent:
                    messages = _ensure_identity_prompt(messages, config)
                ctx_cfg = ContextConfig(
                    top_k=config.memory.context_top_k,
                    min_score=config.memory.context_min_score,
                    max_context_tokens=config.memory.context_max_tokens,
                    relevant_only=select_sources,
                )
                enriched = inject_context(
                    query_text,
                    messages,
                    memory_backend,
                    config=ctx_cfg,
                    facts=facts,
                )
                # Rebuild after identity/context merging so downstream engine
                # adapters always receive exactly one system message.
                from friday.server.models import ChatMessage

                new_msgs = []
                for msg in enriched:
                    new_msgs.append(
                        ChatMessage(
                            role=msg.role.value,
                            content=msg.content,
                            timestamp_ms=msg.metadata.get("timestamp_ms"),
                            name=msg.name,
                            tool_calls=[
                                {
                                    "id": tool_call.id,
                                    "type": "function",
                                    "function": {
                                        "name": tool_call.name,
                                        "arguments": tool_call.arguments,
                                    },
                                }
                                for tool_call in (msg.tool_calls or [])
                            ]
                            or None,
                            tool_call_id=getattr(msg, "tool_call_id", None),
                        )
                    )
                request_body.messages = new_msgs
        except Exception:
            logging.getLogger("friday.server").debug(
                "Memory context injection failed",
                exc_info=True,
            )

    # Decide before injecting Friday's own system message. Custom instructions,
    # private memory and caller-provided tool transcripts stay out of review.
    request_body._allow_verification = (
        select_sources and not personal_note and not request_body._workflow
        and all(m.role in ("user", "assistant") and not m.tool_calls and not m.name
                for m in request_body.messages)
    )

    # Only the server can authorize the single public user question. Do
    # this before adding identity, capabilities or any system instructions.
    from friday.engine.vaaya_privacy import public_question

    if (
        not (caller_supplied_system or request_body.tools or request_body.project_id
             or personal_note or candidate or request_body._workflow)
        and len(request_body.messages) == 1
        and (first := request_body.messages[0]).role == "user"
        and not (first.name or first.tool_calls or first.tool_call_id)
        and public_question(first.content)
    ):
        request_body._public_question = first.content
    if model.startswith(PUBLIC_PREFIXES):
        from friday.engine.public_chat import ACTIVE_MODELS, MAINTENANCE
        from friday.engine.vaaya import CHAT_MODELS

        if model in MAINTENANCE:
            raise HTTPException(status_code=503, detail="Model under maintenance.")
        if model not in CHAT_MODELS and model not in ACTIVE_MODELS:
            raise HTTPException(status_code=400, detail="Unknown public gateway model.")
        if not request_body._public_question:
            raise HTTPException(
                status_code=400,
                detail="This gateway accepts standalone public questions only. Use Groq for this chat.",
            )

    # Tell Friday about the actual running setup. Preserve caller-controlled
    # system prompts and the raw client-supplied tool-calling API.
    direct_lookup_allowed = False
    if snapshot is not None:
        from friday.agents.context_sources import CAPABILITIES
        from friday.server.capabilities import (
            capability_instructions,
            describe_workflows,
        )
        from friday.server.models import ChatMessage

        if planning_scope and turn and (turn.planning or combined_plan):
            from friday.agents.specialists.availability import (
                permits_recall,
                saved_limits,
            )
            if permits_recall(turns):
                request_body._offer_plan_preference = (
                    not request_body.project_id and not request_body.conversation_only
                )
                request_body._planning_limits = await asyncio.to_thread(
                    saved_limits, personal, planning_scope,
                    request_body.request_id, request_body.conversation_id, now,
                )
        if (request_body.messages
                and request_body.messages[-1].role == "user"
                and CAPABILITIES.fullmatch(request_body.messages[-1].content)):
            answer = describe_workflows(
                snapshot,
                tools_only="tools" in request_body.messages[-1].content.casefold(),
            )
            if request_body.stream:
                return _stream_unavailable_action(model, answer)
            return ChatCompletionResponse(
                model=model,
                choices=[Choice(message=ChoiceMessage(role="assistant", content=answer))],
                usage=UsageInfo(),
            )
        if use_server_agent:
            # The UI workflow descriptions can change between attempts (e.g.
            # a custom tool replaces the built-in one). Keep the pre-Phase VI
            # fingerprint, including tool names, memory context and permissions.
            stable = {key: value for key, value in snapshot.items() if key != "workflows"}
            request_body._retry_system_content = capability_instructions(stable) + personal_note
        capability_text = capability_instructions(snapshot)
        capability_text += personal_note
        if not use_server_agent and not any(m.role == "system" for m in request_body.messages):
            # Direct engine paths lack an agent to supply the identity.
            identity = _ensure_identity_prompt([], config)
            if identity:
                capability_text = f"{identity[0].text}\n\n{capability_text}"
        direct_lookup_allowed = (use_server_agent and len(request_body.messages) == 1
                                 and request_body.messages[0].role == "user")
        if (
            direct_lookup_allowed
            and not personal_note
            and not candidate
            and not request_body.messages[0].name
            and not request_body.messages[0].tool_calls
            and not request_body.messages[0].tool_call_id
            and snapshot.get("agent") == "native_openhands"
        ):
            # Keep the full message for retries and all other consumers.
            request_body._compact_capabilities = capability_instructions(
                snapshot, include_directory=False
            )
        request_body.messages.insert(0, ChatMessage(role="system", content=capability_text))

    # Run complexity analysis on the last user message
    complexity_info = None
    query_text_for_complexity = ""
    for m in reversed(request_body.messages):
        if m.role == "user" and m.content:
            query_text_for_complexity = m.content
            break
    if query_text_for_complexity:
        try:
            from friday.learning.routing.complexity import (
                adjust_tokens_for_model,
                score_complexity,
            )

            cr = score_complexity(query_text_for_complexity)
            suggested = adjust_tokens_for_model(
                cr.suggested_max_tokens,
                model,
            )
            # Leave prompt room when the automatic output suggestion alone
            # would exhaust a whole Groq minute before the first token.
            ai = getattr(config, "intelligence", None)
            if (use_server_agent and model.startswith("groq/")
                    and model == getattr(ai, "default_model", None)
                    and "max_tokens" not in request_body.model_fields_set):
                limits = getattr(ai, "provider_limits", {})
                tpm = limits.get(model, {}).get("tpm", limits.get("groq", {}).get("tpm"))
                if type(tpm) is int and 0 < tpm <= suggested:
                    suggested = max(1, tpm // 2)
            complexity_info = ComplexityInfo(
                score=cr.score,
                tier=cr.tier,
                suggested_max_tokens=suggested,
            )
        except Exception:
            logging.getLogger("friday.server").debug(
                "Complexity analysis failed",
                exc_info=True,
            )

    # An explicit client limit is a ceiling, even for a reasoning model.
    # Auto mode uses the same policy for the web client and API callers.
    if "max_tokens" not in request_body.model_fields_set:
        base = getattr(getattr(config, "intelligence", None), "max_tokens", None)
        if type(base) is not int or base < 1:
            base = request_body.max_tokens
        request_body.max_tokens = max(
            base, complexity_info.suggested_max_tokens if complexity_info else 0
        )

    if not use_server_agent and not request_body.tools and not caller_supplied_system:
        unavailable = _unavailable_direct_action(query_text_for_complexity)
        if unavailable:
            if request_body.stream:
                return _stream_unavailable_action(model, unavailable)
            return ChatCompletionResponse(
                model=model,
                choices=[Choice(message=ChoiceMessage(role="assistant", content=unavailable))],
                usage=UsageInfo(),
                complexity=complexity_info,
            )

    if request_body.stream:
        # When the client passes `tools`, stream the model's raw
        # OpenAI-compat function-calling decision directly from the engine
        # (bypassing the agent) — the streaming mirror of the non-streaming
        # #454 fix. Routing client-supplied tools through a server-side agent
        # would execute the agent's different tool set and drop the raw tool
        # call the caller expects (#414).
        #
        # Without client-supplied tools, keep streaming requests on the
        # configured server agent so its server-side tool loop is available
        # to the desktop UI and other stream:true clients (#735). Fall back to
        # direct token streaming when no tool-bearing agent is configured.
        if request_body.tools:
            return await _handle_stream_tools(
                engine,
                model,
                request_body,
                complexity_info,
                app_config=config,
                bus=getattr(request.app.state, "bus", None),
                memory_service=getattr(request.app.state, "memory_service", None),
            )
        if use_server_agent:
            return await _handle_agent_stream(
                agent,
                model,
                request_body,
                complexity_info,
                trace_store=getattr(request.app.state, "trace_store", None),
                bus=getattr(request.app.state, "bus", None),
                direct_lookup_allowed=direct_lookup_allowed,
                allow_source_selection=select_sources,
                configured_timezone=getattr(getattr(config, "system_prompt", None), "timezone", ""),
                memory_service=getattr(request.app.state, "memory_service", None),
                timeout_seconds=getattr(
                    getattr(config, "server", None),
                    "agent_stream_timeout_seconds",
                    _AGENT_STREAM_TIMEOUT_SECONDS,
                ),
            )
        return await _handle_stream(
            engine,
            model,
            request_body,
            complexity_info,
            trace_store=getattr(request.app.state, "trace_store", None),
            app_config=config,
            bus=getattr(request.app.state, "bus", None),
            memory_service=getattr(request.app.state, "memory_service", None),
        )

    # Non-streaming: use agent if available, otherwise direct engine call.
    #
    # EXCEPTION: when the client explicitly passed `tools`, they're asking
    # for raw OpenAI-compat function-calling — return the model's
    # tool_call decision verbatim. Routing through `_handle_agent` would
    # call `agent.run(input_text)`, which IGNORES `request_body.tools`,
    # runs the agent's own internal tool loop with its own (different)
    # tool spec, and returns only `result.content` — so the model's
    # tool_calls vanish and the user sees a generic acknowledgement
    # (e.g. "Understood. If you have another request...") that the
    # agent's re-prompted LLM produced. See #414.
    #
    # If a future caller needs agent orchestration WITH client-supplied
    # tools (e.g. injecting MCP tools through this endpoint and wanting
    # the agent to execute them), add an explicit opt-in header rather
    # than removing this guard — silent re-routing is what produced #414.
    # ``_handle_agent`` (sync ``agent.run()``) and ``_handle_direct`` (sync
    # ``engine.generate()``) both make blocking upstream calls; run them in a
    # worker thread so a slow/wedged non-streaming request can't stall the
    # event loop and every other concurrent request with it.
    if use_server_agent:
        completed_research = []
        prior_actions = []
        current_actions = []

        def collect_research(result) -> None:
            if (result.success and result.content and result.metadata.get("_verified_web_source")
                    and not result.metadata.get("outcome_unknown")
                    and not result.metadata.get("injection_flagged") and len(completed_research) < 2):
                completed_research.append(result)

        def collect_action(receipt) -> None:
            if len(prior_actions) < 32:
                prior_actions.append(receipt)

        def collect_item_result(result) -> None:
            if len(current_actions) < 32 and _successful_item_receipts([result]):
                current_actions.append(result)

        cancel_event = threading.Event()
        timeout = _agent_deadline(getattr(getattr(config, "server", None), "agent_stream_timeout_seconds", None))
        deadline = asyncio.timeout(timeout)
        try:
            async with deadline:
                response = await asyncio.to_thread(
                    _handle_agent,
                    agent,
                    model,
                    request_body,
                    complexity_info,
                    cancel_event=cancel_event,
                    specialist_deadline=_specialist_deadline(timeout),
                    trace_store=getattr(request.app.state, "trace_store", None),
                    bus=getattr(request.app.state, "bus", None),
                    research_callback=collect_research,
                    action_callback=collect_action,
                    item_result_callback=collect_item_result,
                    direct_lookup_allowed=direct_lookup_allowed,
                    allow_source_selection=select_sources,
                    configured_timezone=getattr(getattr(config, "system_prompt", None), "timezone", ""),
                )
        except asyncio.CancelledError:
            cancel_event.set()
            raise
        except Exception as exc:
            cancel_event.set()
            reason = ("The request timed out. Check your results before retrying. "
                      "An action may still finish." if deadline.expired() else _agent_error_message(exc))
            detail = (reason + _historical_action_summary(prior_actions)
                      + _current_action_summary(current_actions))
            excerpts = _research_excerpts(completed_research)
            if excerpts:
                detail += "\n\nExcerpts from completed web lookups (unverified source content):\n\n" + excerpts
            if not deadline.expired() and status_for(exc) == 429:
                raise _rate_limit_response(exc, detail) from exc
            raise HTTPException(status_code=504 if deadline.expired() else 500, detail=detail) from exc
    else:
        bus = getattr(request.app.state, "bus", None)
        try:
            response = await asyncio.to_thread(
                _handle_direct,
                engine,
                model,
                request_body,
                bus=bus,
                complexity_info=complexity_info,
                app_config=config,
            )
        except Exception as exc:
            if status_for(exc) == 429:
                raise _rate_limit_response(exc, _agent_error_message(exc)) from exc
            raise

    # Hand the completed exchange to the background memory service.
    _remember_exchange(
        getattr(request.app.state, "memory_service", None),
        query_text_for_complexity,
        response,
        bus=getattr(request.app.state, "bus", None),
        source="server.chat",
    )
    return response


def _response_content(response) -> str:
    """Extract assistant text from an OpenAI-compatible response object."""
    content = ""
    choices = getattr(response, "choices", None)
    if choices:
        content = getattr(choices[0].message, "content", "") or ""
    return content


def _record_completed_exchange(
    memory_service,
    user_text: str,
    assistant_text: str,
    *,
    bus=None,
    source: str = "server.chat",
) -> None:
    """Publish or submit a completed exchange without blocking a reply."""
    if not user_text or (assistant_text or "").lstrip().startswith(
        ("**Connected sources**", "**GitHub skill**", "**GitHub preview**", "**Tool result**")
    ):
        return
    try:
        if bus is not None:
            from friday.memory import publish_completed_exchange

            publish_completed_exchange(
                bus,
                user_text,
                assistant_text,
                source=source,
            )
        elif memory_service is not None:
            memory_service.submit(user_text, assistant_text)
    except Exception:  # noqa: BLE001 — memory is best-effort, never fail a reply
        logging.getLogger("friday.server").debug(
            "Memory submit failed",
            exc_info=True,
        )


def _remember_exchange(
    memory_service,
    user_text: str,
    response,
    *,
    bus=None,
    source: str = "server.chat",
) -> None:
    """Record a completed non-streaming exchange."""
    _record_completed_exchange(
        memory_service,
        user_text,
        _response_content(response),
        bus=bus,
        source=source,
    )


def _engine_key_for_model(engine: Any, model: str) -> str | None:
    """Resolve the engine that advertised *model* through wrapper layers."""
    from friday.engine.multi import MultiEngine
    from friday.security.guardrails import GuardrailsEngine
    from friday.telemetry.instrumented_engine import InstrumentedEngine

    current = engine
    while current is not None:
        if isinstance(current, MultiEngine):
            return current.engine_key_for(model)
        if isinstance(current, InstrumentedEngine):
            current = current._inner
            continue
        if isinstance(current, GuardrailsEngine):
            current = current._engine
            continue
        engine_id = getattr(current, "engine_id", None)
        return engine_id if isinstance(engine_id, str) else None
    return None


def _actual_model(engine: Any, requested: str) -> str:
    router = _fallback_router(engine)
    return (router.active_model() or requested) if router is not None else requested


def _local_engine_advertises(
    engine: Any, model: str, *, known_models: set[str] | None = None
) -> bool:
    """Whether a non-cloud engine behind *engine* lists *model* verbatim.

    Local OpenAI-compatible servers such as LM Studio advertise
    ``publisher/model`` IDs (e.g. ``qwen/qwen3-4b-2507``) that look like
    OpenRouter IDs to :func:`~friday.server.cloud_router.is_cloud_model`.
    When a local engine lists the exact ID, it owns the model.
    """
    from friday.engine.multi import MultiEngine
    from friday.security.guardrails import GuardrailsEngine
    from friday.telemetry.instrumented_engine import InstrumentedEngine

    current = engine
    mapped_owner = False
    while True:
        if isinstance(current, InstrumentedEngine):
            current = current._inner
        elif isinstance(current, GuardrailsEngine):
            current = current._engine
        elif isinstance(current, MultiEngine):
            key = current.engine_key_for(model)
            current = next((eng for k, eng in current._engines if k == key), None)
            if current is None:
                return False
            mapped_owner = True
        else:
            break
    if getattr(current, "is_cloud", False) is True:
        return False
    if mapped_owner:
        return True
    if known_models is not None:
        return model in known_models
    try:
        return model in current.list_models()
    except Exception:
        logging.getLogger("friday.server").debug(
            "Local model discovery failed; keeping ambiguous provider IDs local"
        )
        return "/" in model


def _uses_direct_cloud_router(engine: Any, model: str) -> bool:
    """Whether *model* should bypass the configured engine for direct cloud."""
    from friday.server.cloud_router import get_provider, is_cloud_model

    if not is_cloud_model(model):
        return False
    engine_key = _engine_key_for_model(engine, model)
    if engine_key in ("litellm", *BUDGETED):
        return False
    if engine_key == "nim":
        # Bare org/model IDs belong to the configured NIM backend. Explicit
        # cloud-provider namespaces and native cloud IDs retain their route.
        # Do not make a blocking model-list HTTP request on every chat turn.
        provider = get_provider(model)
        return "/" not in model or model.startswith(f"{provider}/")
    provider = get_provider(model)
    if model.startswith(f"{provider}/"):
        return True
    return not _local_engine_advertises(engine, model)


def _handle_direct(
    engine,
    model: str,
    req: ChatCompletionRequest,
    bus=None,
    complexity_info=None,
    app_config=None,
) -> ChatCompletionResponse:
    """Direct engine call without agent."""
    messages = _direct_messages(req, app_config)
    fallback_router = _fallback_router(engine)
    if fallback_router is not None:
        fallback_router.reset_active_model()
    kwargs: dict[str, Any] = {}
    if req.tools:
        kwargs["tools"] = req.tools
    if bus:
        from friday.telemetry.instrumented_engine import InstrumentedEngine
        from friday.telemetry.wrapper import instrumented_generate

        # `app.state.engine` may already be an InstrumentedEngine (the
        # common case when telemetry is wired in). If we then wrap it
        # with `instrumented_generate`, BOTH layers fire a
        # TELEMETRY_RECORD per call:
        #
        #   - InstrumentedEngine.generate() publishes a FULL record
        #     (energy_joules, GPU stats, token_counting_version, ...).
        #   - instrumented_generate() publishes a BARE record (timing +
        #     tokens only; no energy meter, no version stamp).
        #
        # The doubled count was the dominant driver of the bimodal
        # Wh/token distribution on the public leaderboard.
        #
        # The fix below is NOT "unwrap and call instrumented_generate":
        # that would have replaced "doubled records" with "every
        # request emits only a bare record with no energy / no version",
        # which the leaderboard's `current_methodology_only=True` filter
        # would then drop entirely. Instead, when the engine is already
        # an InstrumentedEngine, skip the wrapper and call `generate`
        # directly — InstrumentedEngine publishes the full per-record
        # event itself with energy + version intact. Only fall back to
        # the lightweight wrapper for engines that aren't already
        # instrumented.
        if isinstance(engine, InstrumentedEngine):
            result = engine.generate(
                messages,
                model=model,
                temperature=req.temperature,
                max_tokens=req.max_tokens,
                **kwargs,
            )
        else:
            result = instrumented_generate(
                engine,
                messages,
                model=model,
                bus=bus,
                temperature=req.temperature,
                max_tokens=req.max_tokens,
                **kwargs,
            )
    else:
        result = engine.generate(
            messages,
            model=model,
            temperature=req.temperature,
            max_tokens=req.max_tokens,
            **kwargs,
        )
    content = result.get("content", "")
    usage = result.get("usage", {})

    choice_msg = ChoiceMessage(role="assistant", content=content)
    # Include tool calls if present
    tool_calls = result.get("tool_calls")
    if tool_calls:
        choice_msg.tool_calls = [
            {
                "id": tc.get("id", ""),
                "type": "function",
                "function": {
                    "name": tc.get("name", ""),
                    "arguments": tc.get("arguments", "{}"),
                },
            }
            for tc in tool_calls
        ]

    return ChatCompletionResponse(
        model=_actual_model(engine, model),
        choices=[
            Choice(
                message=choice_msg,
                finish_reason=result.get("finish_reason", "stop"),
            )
        ],
        usage=UsageInfo(
            prompt_tokens=usage.get("prompt_tokens", 0),
            completion_tokens=usage.get("completion_tokens", 0),
            total_tokens=usage.get("total_tokens", 0),
        ),
        complexity=complexity_info,
    )


# _handle_agent runs on a worker thread (via asyncio.to_thread) for both
# the streaming and non-streaming routes, so concurrent requests against
# the same shared agent execute on real OS threads and can genuinely
# interleave. A lock per agent *instance* serializes the
# override-run-restore critical section below so one request's temporary
# `model` override can never be read as another's "original" value (#759).
# Key by object identity rather than by the agent itself: custom agents may be
# unhashable or may not support weak references.  The values are weak so this
# registry retains neither the agent nor an idle lock.  A caller keeps the lock
# alive from lookup through the full override/run/restore critical section.
_agent_model_locks: "weakref.WeakValueDictionary[int, threading.Lock]" = (
    weakref.WeakValueDictionary()
)
_agent_model_locks_guard = threading.Lock()


def _get_agent_model_lock(agent: Any) -> threading.Lock:
    """Return the lock serializing model overrides for *agent*, creating it
    on first use. One lock per agent instance, not global, so unrelated
    agents don't serialize against each other."""
    agent_id = id(agent)
    with _agent_model_locks_guard:
        lock = _agent_model_locks.get(agent_id)
        if lock is None:
            lock = threading.Lock()
            _agent_model_locks[agent_id] = lock
        return lock


def _handle_agent(
    agent,
    model: str,
    req: ChatCompletionRequest,
    complexity_info=None,
    *,
    trace_store=None,
    bus=None,
    cancel_event=None,
    specialist_deadline=None,
    progress_callback=None,
    research_callback=None,
    action_callback=None,
    item_result_callback=None,
    direct_lookup_allowed=False,
    allow_source_selection=False,
    configured_timezone="",
) -> ChatCompletionResponse:
    """Run through agent.

    When *trace_store* is set, the agent run is wrapped in a
    ``TraceCollector`` (mirroring ``system/orchestrator.py``) so every
    completion records a ``Trace`` to ``traces.db``. Previously this endpoint
    called ``agent.run()`` raw, so the server never produced traces:
    ``traces.db`` stayed empty and spec_search's cold-start gate
    (``check_readiness``, min 20 traces) could never open.
    """
    from friday.agents._stubs import AgentContext

    # Build context from prior messages
    ctx = AgentContext()
    ctx.metadata["specialist_deadline"] = specialist_deadline
    ctx.metadata["planning_limits"] = req._planning_limits
    ctx.metadata["planning_interpreter"] = req._planning_interpreter
    ctx.metadata["prepared_turn"] = req._prepared_turn
    ctx.metadata["workflow"] = req._workflow
    ctx.metadata["reply_reviews"] = req._reply_reviews
    ctx.metadata["allow_source_selection"] = allow_source_selection
    ctx.metadata["allow_verification"] = req._allow_verification
    ctx.metadata["public_question"] = req._public_question
    ctx.metadata["direct_lookup_allowed"] = direct_lookup_allowed
    if req._compact_capabilities is not None:
        ctx.metadata["compact_capabilities"] = req._compact_capabilities
    ctx.metadata["configured_timezone"] = configured_timezone
    if len(req.messages) > 1:
        prior = _to_messages(req.messages[:-1])
        for m in prior:
            ctx.conversation.add(m)

    # Last message is the input
    input_text = req.messages[-1].content if req.messages else ""

    from friday.agents.prompt_loader import load_system_prompt_override

    bare_capture = _BARE_TASK_CAPTURE.fullmatch(input_text or "")
    bare_item = _BARE_GENERIC_ITEM.fullmatch(input_text or "")
    if ((bare_capture or bare_item) and direct_lookup_allowed
            and callable(getattr(agent, "_can_direct_lookup", None)) and agent._can_direct_lookup()
            and not load_system_prompt_override(getattr(agent, "agent_id", ""))
            and not any(message.role == "user" and (message.content or "").strip()
                        for message in req.messages[:-1])):
        content = ("What should I call the task? I haven't saved it yet." if bare_capture
                   else "Which item do you mean? Nothing has been changed.")
        return ChatCompletionResponse(model=model, choices=[Choice(message=ChoiceMessage(content=content))])

    if (_BARE_DEADLINE_REMINDER.fullmatch(input_text or "") and direct_lookup_allowed
            and callable(getattr(agent, "_can_direct_lookup", None)) and agent._can_direct_lookup()
            and not load_system_prompt_override(getattr(agent, "agent_id", ""))
            and not any(message.role == "user" and (message.content or "").strip()
                        for message in req.messages[:-1])):
        catalog = getattr(getattr(agent, "_executor", None), "catalog", None)
        tool_names = {e.spec.name for e in catalog.entries()} if catalog else set()
        if not tool_names.intersection({"reminder", "schedule_reminder", "reminder_schedule"}):
            return ChatCompletionResponse(
                model=model,
                choices=[Choice(message=ChoiceMessage(content=(
                    "I can't schedule a specific reminder from chat yet. "
                    "Which task and deadline would you like to record? "
                    "If daily reminders are enabled, upcoming deadlines can appear there."
                )))],
            )

    # Without any earlier user turn, a bare reference does not identify a
    # target. Ask before the model can guess and execute a write.
    if (_UNRESOLVED_ITEM_REFERENCE.fullmatch(input_text or "")
            and not any(message.role == "user" and (message.content or "").strip()
                        for message in req.messages[:-1])):
        return ChatCompletionResponse(
            model=model,
            choices=[Choice(message=ChoiceMessage(
                content="Which item do you mean? Please provide its title or ID."
            ))],
        )

    logger = logging.getLogger("friday.server")
    t0 = time.time()
    logger.info("[AGENT] _handle_agent: waiting for lock (model=%s, input=%r)", model, input_text[:60])
    with _get_agent_model_lock(agent):
        t_lock = time.time()
        if cancel_event is not None and cancel_event.is_set():
            raise RuntimeError("Request stopped before the agent started")
        logger.info("[AGENT] Acquired model lock in %.3fs (model=%s). Executing agent...", t_lock - t0, model)
        original_model = agent._model
        executor = getattr(agent, "_executor", None)
        previous_cancel_event = getattr(executor, "_cancel_event", None)
        previous_progress_callback = getattr(executor, "_progress_callback", None)
        previous_research_callback = getattr(executor, "_research_callback", None)
        previous_item_result_callback = getattr(executor, "_item_result_callback", None)
        previous_request_id = getattr(executor, "_request_id", None)
        previous_attempt_id = getattr(executor, "_request_attempt_id", None)
        previous_retry_state = getattr(executor, "_is_retry", False)
        previous_request_scope = getattr(executor, "_request_scope", None)
        previous_journal_path = getattr(executor, "_request_journal_path", None)
        previous_fingerprint = getattr(executor, "_request_fingerprint", None)
        attempt_id = uuid.uuid4().hex if req.request_id else None
        is_retry = False
        scope = None
        db_path = None
        operation_id = req.request_id
        if req.request_id and req.conversation_id:
            operation_id = json.dumps([req.conversation_id, req.request_id], ensure_ascii=False)
        context_key = ""
        context_compatible = True
        if req.request_id and executor is not None and hasattr(executor, "_request_id"):
            from friday.prompt.time_context import resolve_timezone
            from friday.tools.item_store import ItemStore
            from friday.tools.item_tools import ItemStoreTool

            zone_name, zone = resolve_timezone(configured_timezone)
            relative_date = any(
                message.role == "user" and _RELATIVE_DATE_REFERENCE.search(message.content or "")
                for message in req.messages
            )
            local_date = datetime.now(zone).date().isoformat() if relative_date else ""
            context_key = hashlib.sha256(json.dumps(
                [zone_name or str(zone), local_date], ensure_ascii=False,
            ).encode("utf-8")).hexdigest()
            item_tool = getattr(executor, "_tools", {}).get("item_store")
            db_path = item_tool._db_path if isinstance(item_tool, ItemStoreTool) else ""
            scope = hashlib.sha256(operation_id.encode("utf-8")).hexdigest()
            with ItemStore(db_path) as store:
                is_retry = store.begin_chat_attempt(scope, attempt_id)
                context_compatible = store.bind_chat_context(scope, attempt_id, context_key)
        if executor is not None and hasattr(executor, "_cancel_event"):
            executor._cancel_event = cancel_event
        if executor is not None and hasattr(executor, "_progress_callback"):
            executor._progress_callback = progress_callback
        if executor is not None and hasattr(executor, "_research_callback"):
            executor._research_callback = research_callback
        if executor is not None and hasattr(executor, "_item_result_callback"):
            executor._item_result_callback = item_result_callback
        if executor is not None and hasattr(executor, "_request_id"):
            executor._request_id = operation_id
            executor._request_attempt_id = attempt_id
            executor._is_retry = is_retry
            executor._request_scope = scope
            executor._request_journal_path = db_path
            if hasattr(executor, "_request_fingerprint"):
                # A user may retry the same request with a different model.
                # Scope findings to the exact messages and request ID instead
                # of the provider, while keeping caller/system context intact.
                executor._request_fingerprint = hashlib.sha256(json.dumps(
                    {"messages": req.retry_messages()},
                    sort_keys=True, ensure_ascii=False,
                ).encode("utf-8")).hexdigest()
                if not context_compatible:
                    executor._request_fingerprint = hashlib.sha256(json.dumps(
                        [executor._request_fingerprint, context_key], ensure_ascii=False,
                    ).encode("utf-8")).hexdigest()
                if scope and attempt_id and context_compatible:
                    try:
                        legacy = hashlib.sha256(json.dumps(
                            {"model": model, "messages": req.retry_messages()},
                            sort_keys=True, ensure_ascii=False,
                        ).encode("utf-8")).hexdigest()
                        with ItemStore(db_path or "") as store:
                            store.migrate_research_fingerprint(
                                scope, attempt_id, legacy, executor._request_fingerprint,
                            )
                    except Exception:
                        logger.warning("Could not migrate research checkpoints", exc_info=True)
                if action_callback and scope and attempt_id:
                    try:
                        with ItemStore(db_path or "") as store:
                            receipts = store.get_prior_action_receipts(
                                scope, attempt_id, executor._request_fingerprint,
                            )
                        for receipt in receipts:
                            action_callback(receipt)
                    except Exception:
                        logger.warning("Could not load prior action receipts", exc_info=True)
                # Prior excerpts reach the error callbacks only through the
                # agent's secured cache-only replay under the current policy.
        has_max_tokens = hasattr(agent, "_max_tokens")
        has_temperature = hasattr(agent, "_temperature")
        original_max_tokens = getattr(agent, "_max_tokens", None)
        original_temperature = getattr(agent, "_temperature", None)
        if model:
            agent._model = model
        if has_max_tokens and req.max_tokens:
            agent._max_tokens = req.max_tokens
        if has_temperature and req.temperature is not None:
            agent._temperature = req.temperature
        router = _fallback_router(getattr(agent, "_engine", None))
        if router is not None:
            router.reset_active_model()
        from friday.engine.cancellation import set_inference_cancel_event, reset_inference_cancel_event

        inference_cancel_token = set_inference_cancel_event(cancel_event)
        try:
            if trace_store is not None:
                from friday.traces.collector import TraceCollector

                collector = TraceCollector(agent, store=trace_store, bus=bus)
                result = collector.run(input_text, context=ctx)
            else:
                result = agent.run(input_text, context=ctx)
            elapsed = time.time() - t_lock
            logger.info("[AGENT] Completed in %.2fs (model=%s, prompt_tokens=%s, completion_tokens=%s)",
                        elapsed, model, result.metadata.get("prompt_tokens"), result.metadata.get("completion_tokens"))
        except Exception as exc:
            elapsed = time.time() - t_lock
            logger.error("[AGENT] Execution failed after %.2fs (model=%s): %s", elapsed, model, exc, exc_info=True)
            raise
        finally:
            reset_inference_cancel_event(inference_cancel_token)
            if executor is not None and hasattr(executor, "_cancel_event"):
                executor._cancel_event = previous_cancel_event
            if executor is not None and hasattr(executor, "_progress_callback"):
                executor._progress_callback = previous_progress_callback
            if executor is not None and hasattr(executor, "_research_callback"):
                executor._research_callback = previous_research_callback
            if executor is not None and hasattr(executor, "_item_result_callback"):
                executor._item_result_callback = previous_item_result_callback
            if executor is not None and hasattr(executor, "_request_id"):
                executor._request_id = previous_request_id
                executor._request_attempt_id = previous_attempt_id
                executor._is_retry = previous_retry_state
                executor._request_scope = previous_request_scope
                executor._request_journal_path = previous_journal_path
                if hasattr(executor, "_request_fingerprint"):
                    executor._request_fingerprint = previous_fingerprint
            agent._model = original_model
            if has_max_tokens:
                agent._max_tokens = original_max_tokens
            if has_temperature:
                agent._temperature = original_temperature

    usage = UsageInfo(
        prompt_tokens=result.metadata.get("prompt_tokens", 0),
        completion_tokens=result.metadata.get("completion_tokens", 0),
        total_tokens=result.metadata.get("total_tokens", 0),
    )

    # Include audio metadata if the agent produced audio (e.g. morning digest)
    audio_meta = None
    audio_path = result.metadata.get("audio_path", "")
    if audio_path:
        from pathlib import Path

        from friday.server.models import AudioMeta

        if Path(audio_path).exists():
            audio_meta = AudioMeta(url="/api/digest/audio")

    from friday.agents.specialists.coordinator import DelegatedResult

    delegated = isinstance(result, DelegatedResult)
    review = None
    if delegated and not ctx.metadata.get("unresolved_actions"):
        review = result.metadata.get("review")
        if review and req._prepared_turn:
            review.revision = req._prepared_turn.revises_plan
            review.can_save = bool(
                req._offer_plan_preference
                and review.limit and review.kind != "portfolio"
            )
    reason = None
    if result.metadata.get("output_truncated"):
        reason = "output_limit"
    elif result.metadata.get("max_turns_exceeded"):
        reason = "step_limit"
    elif result.metadata.get("incomplete"):
        reason = "partial_delegation" if delegated else "partial_report"
    elif result.metadata.get("missing_source"):
        reason = "missing_source"
    elif ctx.metadata.get("unresolved_actions"):
        reason = "unverified_action"
    return ChatCompletionResponse(
        review=review,
        verification=result.metadata.get("verification"),
        reply_preview=(
            result.metadata.get("reply_preview")
            if delegated and not reason else None
        ),
        specialists=result.metadata["delegation"] if delegated else None,
        model=_actual_model(getattr(agent, "_engine", None), model),
        interruption_reason=reason,
        choices=[
            Choice(
                message=ChoiceMessage(
                    role="assistant",
                    content=_verified_agent_content(
                        result, input_text, intent=ctx.metadata.get("item_intent"),
                        unresolved=ctx.metadata.get("unresolved_actions", 0),
                    ),
                    audio=audio_meta,
                ),
                finish_reason="length" if reason == "output_limit" else "stop",
            )
        ],
        usage=usage,
        complexity=complexity_info,
        tool_outcomes=[
            ToolOutcome(
                tool=item.tool_name,
                status=(
                    "unknown" if item.metadata.get("outcome_unknown")
                    else "success" if item.success else "failure"
                ),
                reused=bool(item.metadata.get("deduplicated")),
            )
            for item in result.tool_results if not item.metadata.get("recovered_receipt")
        ],
    )


def _specialist_deadline(timeout: float) -> float:
    """Keep the last 20% (up to two seconds) for reporting in both chat modes."""
    return time.monotonic() + timeout - min(2, timeout * 0.2)


def _agent_deadline(timeout_seconds) -> float:
    if timeout_seconds is None:
        timeout_seconds = _AGENT_STREAM_TIMEOUT_SECONDS
    if (isinstance(timeout_seconds, bool) or not isinstance(timeout_seconds, (int, float))
            or not math.isfinite(timeout_seconds) or timeout_seconds <= 0):
        raise HTTPException(
            status_code=500,
            detail="server.agent_stream_timeout_seconds must be a positive finite number",
        )
    return timeout_seconds


async def _handle_agent_stream(
    agent,
    model: str,
    req: ChatCompletionRequest,
    complexity_info=None,
    *,
    trace_store=None,
    bus=None,
    memory_service=None,
    timeout_seconds=None,
    direct_lookup_allowed=False,
    allow_source_selection=False,
    configured_timezone="",
):
    """Run the configured agent and return its result as an SSE response.

    Agents own the tool-execution loop, which is synchronous today.  Run that
    loop in a worker thread and stream its final answer once complete.  This
    keeps ``stream:true`` clients (including the desktop UI) on the same agent
    and configured toolkit as non-streaming requests instead of bypassing the
    agent and silently dropping server-side tools.

    Requests that explicitly supply OpenAI ``tools`` continue to use
    ``_handle_stream_tools`` so their raw tool-call deltas are preserved.
    """
    timeout_seconds = _agent_deadline(timeout_seconds)
    chunk_id = f"chatcmpl-{uuid.uuid4().hex[:12]}"
    cancel_event = threading.Event()
    query_text = ""
    for message in reversed(req.messages):
        if message.role == "user" and message.content:
            query_text = message.content
            break

    async def generate():
        logger = logging.getLogger("friday.server")
        t_stream_start = time.time()
        logger.info("[AGENT-STREAM] Started SSE stream for model=%s query=%r", model, query_text[:60])
        first_chunk = ChatCompletionChunk(
            id=chunk_id,
            model=model,
            choices=[StreamChoice(delta=DeltaMessage(role="assistant"))],
        )
        yield f"data: {first_chunk.model_dump_json()}\n\n"

        loop = asyncio.get_running_loop()
        progress: asyncio.Queue[tuple[str, dict]] = asyncio.Queue()
        seen_outcomes: Counter[tuple[str, str, bool]] = Counter()
        completed_research = []
        prior_actions = []
        current_actions = []

        def publish_progress(event: str, data: dict) -> None:
            if not cancel_event.is_set():
                loop.call_soon_threadsafe(progress.put_nowait, (event, data))

        def publish_research(result) -> None:
            if (result.success and result.content and result.metadata.get("_verified_web_source")
                    and not result.metadata.get("outcome_unknown")
                    and not result.metadata.get("injection_flagged") and not cancel_event.is_set()):
                def record() -> None:
                    if len(completed_research) < 2:
                        completed_research.append(result)
                loop.call_soon_threadsafe(record)

        def partial_research() -> str:
            excerpt = _research_excerpts(completed_research)
            if not excerpt:
                return ""
            return "\n\nExcerpts from completed web lookups (unverified source content):\n\n" + excerpt

        def publish_action(receipt) -> None:
            if not cancel_event.is_set():
                def record() -> None:
                    if len(prior_actions) < 32:
                        prior_actions.append(receipt)
                loop.call_soon_threadsafe(record)

        def partial_actions() -> str:
            return _historical_action_summary(prior_actions) + _current_action_summary(current_actions)

        def publish_item_result(result) -> None:
            if not cancel_event.is_set() and _successful_item_receipts([result]):
                def record() -> None:
                    if len(current_actions) < 32:
                        current_actions.append(result)
                loop.call_soon_threadsafe(record)

        def progress_frame(event: str, data: dict) -> str:
            if event == "tool_result":
                seen_outcomes[(data["tool"], data["status"], data["reused"])] += 1
            return f"event: {event}\ndata: {json.dumps(data)}\n\n"

        worker = asyncio.create_task(
            asyncio.to_thread(
                    _handle_agent,
                    agent,
                    model,
                    req,
                    complexity_info,
                    trace_store=trace_store,
                    bus=bus,
                    cancel_event=cancel_event,
                    specialist_deadline=_specialist_deadline(timeout_seconds),
                    progress_callback=publish_progress,
                    research_callback=publish_research,
                    action_callback=publish_action,
                    item_result_callback=publish_item_result,
                    direct_lookup_allowed=direct_lookup_allowed,
                    allow_source_selection=allow_source_selection,
                    configured_timezone=configured_timezone,
            )
        )
        pending_progress = None
        try:
            deadline = loop.time() + timeout_seconds
            while not worker.done():
                pending_progress = asyncio.create_task(progress.get())
                done, _ = await asyncio.wait(
                    {worker, pending_progress},
                    timeout=max(0, deadline - loop.time()),
                    return_when=asyncio.FIRST_COMPLETED,
                )
                if not done:
                    raise asyncio.TimeoutError
                if pending_progress in done:
                    event, data = pending_progress.result()
                    pending_progress = None
                    yield progress_frame(event, data)
                else:
                    pending_progress.cancel()
                    pending_progress = None
            response = await worker
            while not progress.empty():
                event, data = progress.get_nowait()
                yield progress_frame(event, data)
            logger.info("[AGENT-STREAM] Completed for model=%s in %.2fs", model, time.time() - t_stream_start)
        except asyncio.TimeoutError:
            cancel_event.set()
            worker.cancel()
            logger.error("[AGENT-STREAM] Timed out after %ss waiting for agent (model=%s)", timeout_seconds, model)
            yield 'event: request_interrupted\ndata: {"reason":"timeout"}\n\n'
            error_chunk = ChatCompletionChunk(
                id=chunk_id,
                model=model,
                choices=[
                    StreamChoice(
                        delta=DeltaMessage(
                            content=(
                                "The request timed out. Some actions may still be running "
                                "or may already have completed. Check your results before "
                                "retrying to avoid duplicates." + partial_actions() + partial_research()
                            ),
                        ),
                        finish_reason="stop",
                    )
                ],
            )
            yield f"data: {error_chunk.model_dump_json()}\n\n"
            yield "data: [DONE]\n\n"
            return
        except asyncio.CancelledError:
            cancel_event.set()
            worker.cancel()
            raise
        except Exception as exc:
            logger.error(
                "[AGENT-STREAM] Error for model=%s after %.2fs: %s",
                model,
                time.time() - t_stream_start,
                exc,
                exc_info=True,
            )
            yield 'event: request_interrupted\ndata: {"reason":"error"}\n\n'
            error_chunk = ChatCompletionChunk(
                id=chunk_id,
                model=model,
                choices=[
                    StreamChoice(
                        delta=DeltaMessage(
                            content=_agent_error_message(exc) + partial_actions() + partial_research(),
                        ),
                        finish_reason="stop",
                    )
                ],
            )
            yield f"data: {error_chunk.model_dump_json()}\n\n"
            yield "data: [DONE]\n\n"
            return
        finally:
            if pending_progress is not None:
                pending_progress.cancel()
            if not worker.done():
                cancel_event.set()
                worker.cancel()

        if response.interruption_reason:
            reason = json.dumps({"reason": response.interruption_reason})
            yield f"event: request_interrupted\ndata: {reason}\n\n"
        for outcome in response.tool_outcomes or []:
            key = (outcome.tool, outcome.status, outcome.reused)
            if seen_outcomes[key]:
                seen_outcomes[key] -= 1
            else:
                yield f"event: tool_result\ndata: {outcome.model_dump_json()}\n\n"

        content = _response_content(response)
        if content:
            content_chunk = ChatCompletionChunk(
                id=chunk_id,
                model=response.model,
                choices=[StreamChoice(delta=DeltaMessage(content=content))],
            )
            if response.review or response.reply_preview:
                chunk = content_chunk.model_dump(mode="json")
                if response.review:
                    chunk["review"] = response.review.model_dump(mode="json")
                if response.reply_preview:
                    chunk["reply_preview"] = response.reply_preview
                payload = json.dumps(chunk, ensure_ascii=False, separators=(",", ":"))
                yield f"data: {payload}\n\n"
            else:
                yield f"data: {content_chunk.model_dump_json()}\n\n"

        import json as _json

        finish_chunk = ChatCompletionChunk(
            id=chunk_id,
            model=response.model,
            choices=[
                StreamChoice(delta=DeltaMessage(), finish_reason=response.choices[0].finish_reason),
            ],
        )
        finish_data = _json.loads(finish_chunk.model_dump_json())
        finish_data["usage"] = response.usage.model_dump()
        if response.verification:
            finish_data["verification"] = response.verification
        if complexity_info is not None:
            finish_data["complexity"] = complexity_info.model_dump()
        yield f"data: {_json.dumps(finish_data)}\n\n"

        _record_completed_exchange(
            memory_service,
            query_text,
            content,
            bus=bus,
            source="server.chat.stream",
        )
        yield "data: [DONE]\n\n"

    return StreamingResponse(
        generate(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache, no-transform",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


async def _handle_stream_tools(
    engine,
    model: str,
    req: ChatCompletionRequest,
    complexity_info=None,
    *,
    app_config=None,
    bus=None,
    memory_service=None,
):
    """Stream a raw OpenAI-compat function-calling response via SSE.

    Used when the client passes `tools` together with `stream:true`.  Sources
    tool_calls from ``engine.stream_full()`` (which forwards the tools to the
    backend and parses tool_calls out of the streamed response) and emits them
    as SSE deltas, bypassing the agent entirely.  This is the streaming mirror
    of the non-streaming ``_handle_direct`` tool path.

    Engines without a tool-aware ``stream_full`` override fall back to the
    base-class default (content tokens + a ``stop`` finish_reason, no
    tool_calls) — identical to the prior plain-stream behaviour, so this never
    regresses non-tool-capable engines.
    """
    messages = _direct_messages(req, app_config)
    chunk_id = f"chatcmpl-{uuid.uuid4().hex[:12]}"
    use_cloud = await asyncio.to_thread(_uses_direct_cloud_router, engine, model)
    telemetry_engine = (
        "cloud" if use_cloud else (_engine_key_for_model(engine, model) or "ollama")
    )
    query_text = ""
    for _m in reversed(req.messages):
        if _m.role == "user" and _m.content:
            query_text = _m.content
            break

    async def generate():
        full_content = ""
        actual_model = model
        fallback_router = _fallback_router(engine)
        if fallback_router is not None:
            fallback_router.reset_active_model()
        # Send the role chunk first (OpenAI convention).
        first_chunk = ChatCompletionChunk(
            id=chunk_id,
            model=model,
            choices=[StreamChoice(delta=DeltaMessage(role="assistant"))],
        )
        yield f"data: {first_chunk.model_dump_json()}\n\n"

        finish_reason = "stop"
        try:
            async for sc in engine.stream_full(
                messages,
                model=model,
                temperature=req.temperature,
                max_tokens=req.max_tokens,
                tools=req.tools,
            ):
                actual_model = _actual_model(engine, model)
                if sc.content:
                    full_content += sc.content
                    content_chunk = ChatCompletionChunk(
                        id=chunk_id,
                        model=actual_model,
                        choices=[StreamChoice(delta=DeltaMessage(content=sc.content))],
                    )
                    yield f"data: {content_chunk.model_dump_json()}\n\n"
                if sc.tool_calls:
                    tc_chunk = ChatCompletionChunk(
                        id=chunk_id,
                        model=actual_model,
                        choices=[
                            StreamChoice(delta=DeltaMessage(tool_calls=sc.tool_calls))
                        ],
                    )
                    yield f"data: {tc_chunk.model_dump_json()}\n\n"
                if sc.finish_reason:
                    finish_reason = sc.finish_reason
        except Exception as exc:
            import logging

            logging.getLogger("friday.server").error(
                "Tool stream error: %s",
                exc,
                exc_info=True,
            )
            error_chunk = ChatCompletionChunk(
                id=chunk_id,
                model=model,
                choices=[
                    StreamChoice(
                        delta=DeltaMessage(
                            content="\n\n" + _agent_error_message(exc),
                        ),
                        finish_reason="stop",
                    )
                ],
            )
            yield f"data: {error_chunk.model_dump_json()}\n\n"
            yield "data: [DONE]\n\n"
            return

        import json as _json

        finish_data = ChatCompletionChunk(
            id=chunk_id,
            model=actual_model,
            choices=[StreamChoice(delta=DeltaMessage(), finish_reason=finish_reason)],
        )
        finish_dict = _json.loads(finish_data.model_dump_json())
        # Tag the finish chunk with the engine label, matching _handle_stream
        # so UI/telemetry consumers see the same field on the tools path.
        finish_dict.setdefault("telemetry", {})
        finish_dict["telemetry"]["engine"] = (
            _engine_key_for_model(engine, actual_model) or telemetry_engine
        )
        if complexity_info is not None:
            finish_dict["complexity"] = complexity_info.model_dump()
        yield f"data: {_json.dumps(finish_dict)}\n\n"
        if full_content:
            _record_completed_exchange(
                memory_service,
                query_text,
                full_content,
                bus=bus,
                source="server.chat.stream",
            )
        yield "data: [DONE]\n\n"

    return StreamingResponse(
        generate(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "Connection": "keep-alive"},
    )


async def _handle_stream(
    engine,
    model: str,
    req: ChatCompletionRequest,
    complexity_info=None,
    *,
    trace_store=None,
    app_config=None,
    bus=None,
    memory_service=None,
):
    """Stream response using SSE format.

    This no-agent fallback streams straight from the engine, bypassing the
    ``TraceCollector``. When *trace_store* is set we accumulate the streamed
    tokens and record a minimal ``Trace`` once the stream completes
    successfully.
    """
    import time

    from friday.server.cloud_router import stream_cloud, stream_local

    messages = _direct_messages(req, app_config)
    chunk_id = f"chatcmpl-{uuid.uuid4().hex[:12]}"

    # Last user message — recorded as the trace query.
    query_text = ""
    for _m in reversed(req.messages):
        if _m.role == "user" and _m.content:
            query_text = _m.content
            break

    # Route directly to the right backend — bypasses engine routing entirely
    # so broken MultiEngine state can never misdirect requests.
    fallback_router = _fallback_router(engine)
    use_fallback_router = fallback_router is not None and fallback_router.uses_fallbacks(model)
    use_cloud = (
        False if use_fallback_router
        else await asyncio.to_thread(_uses_direct_cloud_router, engine, model)
    )
    telemetry_engine = (
        "cloud" if use_cloud else (_engine_key_for_model(engine, model) or "ollama")
    )

    async def generate():
        started_at = time.time()
        full_content = ""
        actual_model = model
        if fallback_router is not None:
            fallback_router.reset_active_model()
        # Start with the configured route, then correct it below if the
        # MultiEngine safety path deliberately bypasses that route.
        actual_telemetry_engine = telemetry_engine
        # Send role chunk first
        first_chunk = ChatCompletionChunk(
            id=chunk_id,
            model=model,
            choices=[
                StreamChoice(
                    delta=DeltaMessage(role="assistant"),
                )
            ],
        )
        yield f"data: {first_chunk.model_dump_json()}\n\n"

        try:
            # Cloud models → direct cloud API (reads keys from disk).
            # Local models → engine.stream() first so mock engines work in
            # tests.  Fall back to stream_local() only when the engine would
            # mis-route the request to a cloud backend (MultiEngine routing
            # confusion), which is detected by checking the routed engine's
            # is_cloud attribute.
            if use_cloud:
                token_iter = stream_cloud(
                    model, messages, req.temperature, req.max_tokens
                )
            else:
                # Use engine.stream() by default (preserves mock-engine
                # compatibility in tests).  Only fall back to stream_local()
                # when a real MultiEngine would mis-route the local model to a
                # cloud backend — detected via isinstance so mocks are not
                # accidentally matched.
                _use_local_fallback = False
                try:
                    from friday.engine.multi import MultiEngine

                    _inner = getattr(engine, "_inner", engine)
                    if (
                        isinstance(_inner, MultiEngine)
                        and not use_fallback_router
                        and telemetry_engine not in BUDGETED
                    ):
                        _routed = _inner._engine_for(model)
                        if _routed is not None and getattr(_routed, "is_cloud", False):
                            _use_local_fallback = True
                except Exception:
                    pass
                if _use_local_fallback:
                    actual_telemetry_engine = "ollama"
                    token_iter = stream_local(
                        model, messages, req.temperature, req.max_tokens
                    )
                else:
                    logging.getLogger("friday.server").info("[DIRECT-STREAM] Started streaming tokens: model=%s", model)
                    token_iter = engine.stream(
                        messages,
                        model=model,
                        temperature=req.temperature,
                        max_tokens=req.max_tokens,
                    )
            async for token in token_iter:
                actual_model = _actual_model(engine, model)
                if use_fallback_router:
                    actual_telemetry_engine = (
                        _engine_key_for_model(engine, actual_model) or telemetry_engine
                    )
                full_content += token
                chunk = ChatCompletionChunk(
                    id=chunk_id,
                    model=actual_model,
                    choices=[
                        StreamChoice(
                            delta=DeltaMessage(content=token),
                        )
                    ],
                )
                yield f"data: {chunk.model_dump_json()}\n\n"
            logging.getLogger("friday.server").info("[DIRECT-STREAM] Stream completed: model=%s (length=%d, elapsed=%.2fs)",
                                                        model, len(full_content), time.time() - started_at)
        except Exception as exc:
            # Surface errors as a content chunk so the frontend can
            # display them instead of silently failing.
            logging.getLogger("friday.server").error(
                "Stream error: %s",
                exc,
                exc_info=True,
            )
            error_chunk = ChatCompletionChunk(
                id=chunk_id,
                model=actual_model,
                choices=[
                    StreamChoice(
                        delta=DeltaMessage(
                            content="\n\n" + _agent_error_message(exc),
                        ),
                        finish_reason="stop",
                    )
                ],
            )
            yield f"data: {error_chunk.model_dump_json()}\n\n"
            yield "data: [DONE]\n\n"
            return

        # Record a trace for the completed stream (best-effort; never breaks
        # the response). Mirrors the agent path so streamed chats also
        # populate traces.db.
        if trace_store is not None and full_content:
            from friday.traces.collector import record_response_trace

            record_response_trace(
                trace_store,
                query=query_text,
                result=full_content,
                model=actual_model,
                engine=actual_telemetry_engine,
                started_at=started_at,
                ended_at=time.time(),
            )

        if full_content:
            _record_completed_exchange(
                memory_service,
                query_text,
                full_content,
                bus=bus,
                source="server.chat.stream",
            )

        # Send finish chunk with usage data if available
        import json as _json

        finish_data = ChatCompletionChunk(
            id=chunk_id,
            model=actual_model,
            choices=[
                StreamChoice(
                    delta=DeltaMessage(),
                    finish_reason="stop",
                )
            ],
        )
        finish_dict = _json.loads(finish_data.model_dump_json())

        # Tag the finish chunk with the backend that actually yielded tokens,
        # including the explicit local fallback around a stale MultiEngine map.
        finish_dict.setdefault("telemetry", {})
        finish_dict["telemetry"]["engine"] = actual_telemetry_engine

        if complexity_info is not None:
            finish_dict["complexity"] = complexity_info.model_dump()

        yield f"data: {_json.dumps(finish_dict)}\n\n"
        yield "data: [DONE]\n\n"

    return StreamingResponse(
        generate(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "Connection": "keep-alive"},
    )


@router.get("/v1/models")
async def list_models(request: Request) -> ModelListResponse:
    """List selectable engine models for the installed-model picker.

    Direct cloud models live in the Cloud Models tab. Models advertised by a
    configured LiteLLM engine remain here because LiteLLM owns their routing
    and may use provider-qualified IDs that resemble OpenRouter IDs.
    """
    from friday.server.cloud_router import is_cloud_model, list_local_models

    # Prefer engine.list_models() so mock engines work in tests.
    # Filter out direct-cloud model IDs that may appear via MultiEngine, but
    # retain provider-qualified IDs owned by configured engines like LiteLLM or NIM.
    # Fall back to direct Ollama query only when the engine returns nothing.
    engine = request.app.state.engine
    all_ids = await asyncio.to_thread(engine.list_models)
    known_models = set(all_ids)
    model_ids = [
        m
        for m in all_ids
        if not is_cloud_model(m)
        or _engine_key_for_model(engine, m) in ("litellm", "nim", *BUDGETED)
        or _local_engine_advertises(engine, m, known_models=known_models)
    ]
    if not model_ids:
        model_ids = await list_local_models()

    # Keep embed-only models out of the chat model picker. They still work for
    # memory/retrieval via the embedder path; putting them in /v1/models made
    # the UI auto-select nomic-embed-text and fail every generation with 400.
    model_ids = [m for m in model_ids if not is_embed_only_model(m)]

    # Include available free-tier cloud models if their API keys are configured
    from friday.server.cloud_router import _load_keys
    available_keys = _load_keys()
    if available_keys.get("GROQ_API_KEY"):
        groq_models = [
            "groq/openai/gpt-oss-120b",
            "groq/qwen/qwen3.8-27b",
            "groq/openai/gpt-oss-20b",
            "groq/allam-2-7b",
        ]
        for gm in groq_models:
            if gm not in model_ids:
                model_ids.append(gm)

    if available_keys.get("NIM_API_KEY") or available_keys.get("NVIDIA_API_KEY") or os.environ.get("NIM_API_KEY") or os.environ.get("NVIDIA_API_KEY"):
        nim_curated = [
            "nvidia/nemotron-3.5-super-vl-120b-a12b",
            "nvidia/nemotron-3.5-lightning-30b-a3b",
            "nvidia/nemotron-3-ultra-550b-a55b",
            "minimaxai/minimax-m3.1-flash",
            "nvidia/nemotron-3.5-bolt-e4b",
            "nvidia/nemotron-3-nano-omni-30b-a3b-reasoning",
            "moonshotai/kimi-k3.1-pro",
            "z-ai/glm-5.3-flash",
            "mistralai/mistral-large-4-1t-a52b",
        ]
        priority_models = [m for m in nim_curated if m in model_ids]
        other_models = [m for m in model_ids if m not in nim_curated]
        model_ids = priority_models + other_models

    # Put the server's configured model first. The web UI auto-selects
    # chatModels[0] when it has no stored preference, so without this the
    # picker lands on whatever the engine happens to list first (e.g. a 1B
    # model) instead of [intelligence] default_model.
    active_model = getattr(request.app.state, "model", "")
    if active_model and active_model in model_ids:
        model_ids = [active_model] + [m for m in model_ids if m != active_model]

    return ModelListResponse(
        data=[
            ModelObject(
                id=mid,
                owned_by=(
                    _engine_key_for_model(engine, mid)
                    if _engine_key_for_model(engine, mid) in ("litellm", "nim", *BUDGETED)
                    else "friday"
                ),
            )
            for mid in model_ids
        ],
    )


@router.post("/v1/models/pull")
async def pull_model(request: Request):
    """Pull / download a model from the Ollama registry."""
    body = await request.json()
    model_name = body.get("model", "").strip()
    if not model_name:
        raise HTTPException(status_code=400, detail="'model' field is required")

    engine = request.app.state.engine
    engine_name = getattr(request.app.state, "engine_name", "")
    # Only Ollama supports pulling
    if engine_name != "ollama" and getattr(engine, "engine_id", "") != "ollama":
        raise HTTPException(
            status_code=501,
            detail="Model pulling is only supported with the Ollama engine",
        )

    import httpx as _httpx

    host = getattr(engine, "_host", "http://localhost:11434")
    try:
        async with _httpx.AsyncClient(base_url=host, timeout=600.0) as client:
            resp = await client.post(
                "/api/pull",
                json={"name": model_name, "stream": False},
            )
        resp.raise_for_status()
    except (_httpx.ConnectError, _httpx.TimeoutException) as exc:
        raise HTTPException(status_code=502, detail=f"Ollama unreachable: {exc}")
    except _httpx.HTTPStatusError as exc:
        raise HTTPException(
            status_code=exc.response.status_code,
            detail=f"Ollama error: {exc.response.text[:300]}",
        )

    return {"status": "ok", "model": model_name}


@router.delete("/v1/models/{model_name:path}")
async def delete_model(model_name: str, request: Request):
    """Delete a model from Ollama."""
    engine = request.app.state.engine
    engine_name = getattr(request.app.state, "engine_name", "")
    if engine_name != "ollama" and getattr(engine, "engine_id", "") != "ollama":
        raise HTTPException(status_code=501, detail="Only supported with Ollama engine")

    import httpx as _httpx

    host = getattr(engine, "_host", "http://localhost:11434")
    try:
        async with _httpx.AsyncClient(base_url=host, timeout=30.0) as client:
            resp = await client.request(
                "DELETE",
                "/api/delete",
                json={"name": model_name},
            )
        resp.raise_for_status()
    except (_httpx.ConnectError, _httpx.TimeoutException) as exc:
        raise HTTPException(status_code=502, detail=f"Ollama unreachable: {exc}")
    except _httpx.HTTPStatusError as exc:
        raise HTTPException(
            status_code=exc.response.status_code,
            detail=f"Ollama error: {exc.response.text[:300]}",
        )

    return {"status": "deleted", "model": model_name}


@router.post("/v1/cloud/reload")
async def reload_cloud_engine(request: Request):
    """Hot-reload cloud API keys and (re-)initialize the cloud engine.

    Called by the desktop app immediately after the user saves a cloud API
    key so that cloud models become available without a full app restart.
    """
    import os

    submitted_keys: dict[str, str] | None = None
    try:
        body = await request.json()
        raw_keys = body.get("keys") if isinstance(body, dict) else None
        if isinstance(raw_keys, dict):
            submitted_keys = {
                str(k): str(v)
                for k, v in raw_keys.items()
                if str(k).endswith("_API_KEY")
            }
    except Exception:
        submitted_keys = None

    if submitted_keys is not None:
        for key, value in submitted_keys.items():
            if value:
                os.environ[key] = value
            else:
                os.environ.pop(key, None)
    else:
        # Compatibility fallback for non-desktop/manual configurations.
        keys_path = get_config_dir() / "cloud-keys.env"
        if keys_path.exists():
            for raw_line in keys_path.read_text(encoding="utf-8").splitlines():
                line = raw_line.strip()
                if line and not line.startswith("#") and "=" in line:
                    k, v = line.split("=", 1)
                    val = v.strip()
                    if (val.startswith('"') and val.endswith('"')) or (
                        val.startswith("'") and val.endswith("'")
                    ):
                        if len(val) >= 2:
                            val = val[1:-1]
                    os.environ[k.strip()] = val

    # Try to build a fresh CloudEngine.
    try:
        from friday.engine.cloud import CloudEngine
        from friday.engine.multi import MultiEngine

        cloud = CloudEngine()
        if not cloud.health():
            return {
                "status": "no_cloud",
                "message": "No cloud models available (check API keys)",
            }
    except Exception as exc:
        return {"status": "error", "message": str(exc)}

    # Locate the innermost engine, working through InstrumentedEngine layers.
    outer = request.app.state.engine
    inner = getattr(outer, "_inner", outer)

    if isinstance(inner, MultiEngine):
        # Replace or insert the cloud entry in the existing MultiEngine.
        new_engines = [(k, e) for k, e in inner._engines if k != "cloud"]
        new_engines.append(("cloud", cloud))
        inner._engines = new_engines
        inner._refresh_map()
    else:
        # Wrap the existing engine (which may be security-wrapped) with a new
        # MultiEngine that includes the cloud engine.
        engine_name = getattr(request.app.state, "engine_name", "local")
        new_multi = MultiEngine([(engine_name, inner), ("cloud", cloud)])
        if hasattr(outer, "_inner"):
            outer._inner = new_multi
        else:
            request.app.state.engine = new_multi
        request.app.state.engine_name = "multi"

    return {"status": "ok", "message": "Cloud engine reloaded"}


@router.get("/v1/savings")
async def savings(request: Request):
    """Return savings summary compared to cloud providers.

    Only includes telemetry from the current server session so that
    counters start at zero each time a new model + agent is launched.
    """
    from friday.core.config import DEFAULT_CONFIG_DIR
    from friday.server.savings import compute_savings, savings_to_dict
    from friday.telemetry.aggregator import TelemetryAggregator

    db_path = DEFAULT_CONFIG_DIR / "telemetry.db"
    if not db_path.exists():
        empty = compute_savings(0, 0, 0)
        return savings_to_dict(empty)

    session_start = getattr(request.app.state, "session_start", None)

    agg = TelemetryAggregator(db_path)
    try:
        # current_methodology_only excludes pre-fix legacy rows from
        # the leaderboard's per-token efficiency numerator/denominator
        # — see the comment on _time_filter for the bimodal-Wh/token
        # background.
        summary = agg.summary(since=session_start, current_methodology_only=True)
        # Exclude cloud model tokens from savings — only local
        # inference counts toward cost savings.
        _cloud_prefixes = (
            "gpt-",
            "o1-",
            "o3-",
            "o4-",
            "claude-",
            "gemini-",
            "openrouter/",
        )
        local_models = [
            m
            for m in summary.per_model
            if not any(m.model_id.startswith(p) for p in _cloud_prefixes)
        ]
        result = compute_savings(
            prompt_tokens=sum(m.prompt_tokens for m in local_models),
            completion_tokens=sum(m.completion_tokens for m in local_models),
            total_calls=sum(m.call_count for m in local_models),
            session_start=session_start if session_start else 0.0,
            prompt_tokens_evaluated=sum(
                m.prompt_tokens_evaluated for m in local_models
            ),
        )
        return savings_to_dict(result)
    finally:
        agg.close()


@router.post("/v1/telemetry/reset")
async def reset_telemetry(request: Request):
    """Clear all stored telemetry records.

    Useful after updating token-counting methodology — clears
    historical records that were computed under the old rules so
    that the savings dashboard and leaderboard submissions start
    fresh with corrected values.
    """
    from friday.core.config import DEFAULT_CONFIG_DIR
    from friday.telemetry.aggregator import TelemetryAggregator

    monitor = getattr(request.app.state, "ai_meter", None)
    cleared = monitor.clear_local() if monitor else 0
    db_path = DEFAULT_CONFIG_DIR / "telemetry.db"
    if not db_path.exists():
        return {"status": "ok", "records_cleared": cleared}

    agg = TelemetryAggregator(db_path)
    try:
        count = agg.clear()
    finally:
        agg.close()
    return {"status": "ok", "records_cleared": count + cleared}


@router.get("/v1/info")
async def server_info(request: Request):
    """Return server configuration: model, agent, engine."""
    agent = getattr(request.app.state, "agent", None)
    agent_id = getattr(agent, "agent_id", None) if agent else None
    # Fall back to configured agent name if agent didn't instantiate
    if agent_id is None:
        agent_id = getattr(request.app.state, "agent_name", None)
    return {
        "model": getattr(request.app.state, "model", ""),
        "agent": agent_id,
        "engine": getattr(request.app.state, "engine_name", ""),
    }


@router.get("/v1/capabilities")
async def server_capabilities(request: Request):
    """Return the running assistant's exposed tools and product features."""
    from friday.server.capabilities import capability_snapshot

    agent = getattr(request.app.state, "agent", None)
    return capability_snapshot(
        request.app, use_agent=bool(agent is not None and getattr(agent, "_tools", None))
    )


@router.get("/health")
async def health(request: Request):
    """Health check endpoint."""
    engine = request.app.state.engine
    healthy = engine.health()
    if not healthy:
        raise HTTPException(status_code=503, detail="Engine unhealthy")
    return {"status": "ok"}


# ---------------------------------------------------------------------------
# Channel endpoints
# ---------------------------------------------------------------------------


@router.get("/v1/channels")
async def list_channels(request: Request):
    """List available messaging channels."""
    bridge = getattr(request.app.state, "channel_bridge", None)
    if bridge is None:
        return {"channels": [], "message": "Channel bridge not configured"}
    channels = bridge.list_channels()
    return {"channels": channels, "status": bridge.status().value}


@router.post("/v1/channels/send")
async def channel_send(request: Request):
    """Send a message to a channel."""
    bridge = getattr(request.app.state, "channel_bridge", None)
    if bridge is None:
        raise HTTPException(status_code=503, detail="Channel bridge not configured")

    body = await request.json()
    channel_name = body.get("channel", "")
    content = body.get("content", "")
    conversation_id = body.get("conversation_id", "")

    if not channel_name or not content:
        raise HTTPException(
            status_code=400,
            detail="'channel' and 'content' are required",
        )

    ok = bridge.send(channel_name, content, conversation_id=conversation_id)
    if not ok:
        raise HTTPException(status_code=502, detail="Failed to send message")
    return {"status": "sent", "channel": channel_name}


@router.get("/v1/channels/status")
async def channel_status(request: Request):
    """Return channel bridge connection status."""
    bridge = getattr(request.app.state, "channel_bridge", None)
    if bridge is None:
        return {"status": "not_configured"}
    return {"status": bridge.status().value}


# ---------------------------------------------------------------------------
# Security scan endpoint
# ---------------------------------------------------------------------------


@router.get("/v1/security/scan")
async def security_scan():
    """Run a read-only security environment audit and return findings."""
    from friday.cli.scan_cmd import PrivacyScanner

    scanner = PrivacyScanner()
    results = await asyncio.to_thread(scanner.run_all)
    return {
        "has_warnings": any(r.status == "warn" for r in results),
        "has_failures": any(r.status == "fail" for r in results),
        "findings": [
            {
                "name": r.name,
                "status": r.status,
                "message": r.message,
                "platform": r.platform,
            }
            for r in results
        ],
    }


__all__ = ["router"]
