"""Telegram fallback handler for Friday quick capture."""

from __future__ import annotations

import hashlib
import json
from typing import Any, Optional

from openjarvis.capture.quick_capture import CaptureResult, capture_text
from openjarvis.tools.item_store import ItemStore


def capture_message_key(channel: str, conversation_id: str, message_id: str) -> Optional[str]:
    """Use a channel message's stable identity only when all parts are present."""
    if not channel or not conversation_id or not message_id:
        return None
    material = json.dumps([channel, conversation_id, message_id], ensure_ascii=False)
    return "message:" + hashlib.sha256(material.encode("utf-8")).hexdigest()


def format_capture_confirmation(result: CaptureResult) -> str:
    """Format a concise confirmation message for a captured item."""
    due = f" (due {result.item.due_date})" if result.item.due_date else ""
    status = "Already saved" if result.item._idempotency_reused else "Saved"
    return f"{status} [{result.item.item_type}]: {result.item.title}{due}"


def handle_telegram_capture(
    text: str,
    *,
    store: Optional[ItemStore] = None,
    engine: Any = None,
    model: Optional[str] = None,
    idempotency_key: Optional[str] = None,
) -> str:
    """Parse and save a Telegram capture message, returning a confirmation reply."""
    cleaned = text.strip()
    if cleaned.lower().startswith("/capture"):
        cleaned = cleaned[len("/capture") :].strip()
    if not cleaned:
        return "Usage: /capture <note, deadline, hackathon, project, or achievement>"

    result = capture_text(cleaned, store=store, engine=engine, model=model, idempotency_key=idempotency_key)
    return format_capture_confirmation(result)


def register_telegram_capture_handler(
    channel: Any,
    *,
    store: Optional[ItemStore] = None,
    engine: Any = None,
    model: Optional[str] = None,
) -> None:
    """Attach a capture handler to a TelegramChannel (or compatible BaseChannel)."""

    def _on_message(msg: Any) -> None:
        content = getattr(msg, "content", "") or ""
        if not content.strip():
            return
        reply = handle_telegram_capture(
            content,
            store=store,
            engine=engine,
            model=model,
            idempotency_key=capture_message_key(
                str(getattr(msg, "channel", "telegram") or "telegram"),
                str(getattr(msg, "conversation_id", "") or ""),
                str(getattr(msg, "message_id", "") or ""),
            ),
        )
        destination = getattr(msg, "conversation_id", "")
        if destination:
            channel.send(
                destination, reply, conversation_id=getattr(msg, "message_id", "")
            )

    channel.on_message(_on_message)
