"""Private, replace-on-sync knowledge indexes for selected Gmail and Notion content."""

from __future__ import annotations

import os
import secrets
import threading
from datetime import datetime, timezone
from itertools import islice
from pathlib import Path
from typing import Any

import httpx

from openjarvis.connectors import oauth
from openjarvis.connectors.store import KnowledgeStore

SOURCES = ("gmail", "notion")
_LOCK = threading.RLock()
MAX_SELECTION = 20
PER_LABEL = 100


def _path(source: str, suffix: str) -> Path:
    if source not in SOURCES:
        raise ValueError("Unknown chat source")
    return oauth._CONNECTORS_DIR / f"{source}{suffix}"


def credentials(source: str) -> dict:
    tokens = oauth.load_tokens(str(_path(source, ".json"))) or {}
    if source == "gmail" and tokens.get("scope") != oauth.GMAIL_READONLY:
        return {}
    if not (tokens.get("access_token") or tokens.get("token")):
        return {}
    return tokens


def connect(source: str, tokens: dict, account: str) -> None:
    """A grant belongs to one authorization, even on reconnect to the same account."""
    with _LOCK:
        clear(source)
        oauth.save_tokens(
            str(_path(source, ".json")),
            {
                **tokens,
                "chat_link": secrets.token_hex(16),
                "account": account,
            },
        )


def clear(source: str) -> None:
    with _LOCK:
        _path(source, ".chat.json").unlink(missing_ok=True)
        _path(source, ".chat.db").unlink(missing_ok=True)


def state(source: str) -> dict:
    with _LOCK:
        tokens = credentials(source)
        link = tokens.get("chat_link")
        if not link:
            return {}
        config = oauth.load_tokens(str(_path(source, ".chat.json"))) or {}
        if config.get("link") != link:
            config = {"link": link, "selection": [], "cloud": False}
        if not _path(source, ".chat.db").is_file():
            config.pop("synced_at", None)
        return {**config, "account": tokens.get("account", "")}


def _save(source, settings):
    oauth.save_tokens(str(_path(source, ".chat.json")), settings)


def configure(source: str, link: str, selection: list[str], cloud: bool) -> None:
    with _LOCK:
        old = state(source)
        if not link or old.get("link") != link:
            raise ValueError("Account changed. Reload before saving.")
        chosen = sorted(set(selection))
        if not chosen or chosen != old["selection"]:
            clear(source)
            old = {"link": link}
        _save(
            source,
            {
                **old,
                "selection": chosen,
                "cloud": bool(chosen and cloud),
                "version": secrets.token_hex(16),
            },
        )


def gmail_account(token: str) -> str:
    from openjarvis.connectors.gmail import _GMAIL_API_BASE, _gmail_get

    response = _gmail_get(f"{_GMAIL_API_BASE}/profile", token, {})
    response.raise_for_status()
    return response.json()["emailAddress"]


def notion_account(token: str) -> str:
    from openjarvis.connectors.notion import _NOTION_API_BASE, _notion_headers

    response = httpx.get(
        f"{_NOTION_API_BASE}/users/me", headers=_notion_headers(token), timeout=15
    )
    response.raise_for_status()
    bot = response.json()
    return (
        bot.get("bot", {}).get("workspace_name")
        or bot.get("name")
        or "Notion workspace"
    )


def options(source: str, connector: Any) -> list[dict]:
    """Fetch names and IDs only. No bodies are indexed during setup."""
    if source == "gmail":
        from openjarvis.connectors.gmail import _GMAIL_API_BASE, _gmail_get

        def labels(token):
            response = _gmail_get(f"{_GMAIL_API_BASE}/labels", token, {})
            response.raise_for_status()
            return response.json()

        return [
            {"id": x["id"], "name": x["name"], "kind": "label"}
            for x in connector._call_with_refresh(labels).get("labels", [])
        ]

    from openjarvis.connectors.notion import _extract_page_title, _notion_api_search

    cursor = None
    seen = set()
    choices = []
    while True:
        page = _notion_api_search(connector._resolve_token(), cursor=cursor)
        for item in page.get("results", []):
            if (
                item.get("object") in {"page", "data_source"}
                and not item.get("archived")
                and not item.get("in_trash")
            ):
                choices.append(
                    {
                        "id": item["id"],
                        "name": _extract_page_title(item),
                        "kind": item["object"],
                    }
                )
        if not page.get("has_more"):
            return choices
        cursor = page.get("next_cursor")
        if not cursor or cursor in seen:
            raise ValueError("Invalid search cursor")
        seen.add(cursor)


def _selected(source, connector, selected, cancelled):
    if source == "gmail":
        for label in selected:
            if cancelled.is_set():
                return
            yield from islice(connector.sync(label=label), PER_LABEL)
    else:
        yield from connector.sync(selected_ids=set(selected))


def sync(source: str, connector, cancelled: threading.Event) -> None:
    """Build a complete replacement locally, without cloud embeddings."""
    from openjarvis.connectors.pipeline import IngestionPipeline

    grant = state(source)
    if not grant.get("selection"):
        raise ValueError("Choose what Chat can search first")
    staging = _path(source, f".{secrets.token_hex(12)}.db")
    ids = set()

    def documents():
        for doc in _selected(source, connector, grant["selection"], cancelled):
            if cancelled.is_set():
                return
            ids.add(doc.source_id if source == "gmail" else doc.metadata["page_id"])
            # Index the subject and author as well as body text.
            doc.content = "\n".join(filter(None, [doc.title, doc.author, doc.content]))
            yield doc

    try:
        with KnowledgeStore(staging) as store:
            count = IngestionPipeline(store=store).ingest(documents())
        with _LOCK:
            now = state(source)
            if cancelled.is_set() or now.get("version") != grant["version"]:
                return
            os.replace(staging, _path(source, ".chat.db"))
            _save(
                source,
                {
                    **now,
                    "version": secrets.token_hex(16),
                    "synced_at": datetime.now(timezone.utc).isoformat(),
                    "items": len(ids),
                    "chunks": count,
                    "failed": False,
                    "partial": source == "notion" and set(grant["selection"]) != ids,
                },
            )
    except Exception:
        with _LOCK:
            now = state(source)
            if now.get("version") == grant["version"]:
                clear(source)
                _save(
                    source,
                    {
                        "link": grant["link"],
                        "selection": grant["selection"],
                        "cloud": grant["cloud"],
                        "failed": True,
                        "version": secrets.token_hex(16),
                    },
                )
        raise
    finally:
        staging.unlink(missing_ok=True)


def search(source: str, query: str, since=None, until=None) -> tuple[dict, list]:
    with _LOCK:
        grant = state(source)
        if not grant.get("synced_at") or not grant.get("selection"):
            return {}, []
        with KnowledgeStore(_path(source, ".chat.db")) as store:
            results = store.retrieve(
                query, source=source, top_k=12, since=since, until=until
            )
            if not query.strip():
                import json

                from openjarvis.tools.storage._stubs import RetrievalResult

                rows = store._conn.execute(
                    "SELECT content, metadata FROM knowledge_chunks "
                    "WHERE source=? AND deleted_at IS NULL AND chunk_index=0 "
                    "AND (? IS NULL OR timestamp >= ?) "
                    "AND (? IS NULL OR timestamp <= ?) "
                    "ORDER BY timestamp DESC LIMIT 5",
                    (source, since, since, until, until),
                )
                results = [
                    RetrievalResult(
                        content=r[0], source=source, score=0, metadata=json.loads(r[1])
                    )
                    for r in rows
                ]
        return grant, results
