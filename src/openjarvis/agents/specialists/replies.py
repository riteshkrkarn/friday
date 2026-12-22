"""Session-only reply previews. No model or tool can approve or dispatch a draft."""

from __future__ import annotations

import base64
import hashlib
import json
import re
import secrets
import sqlite3
import threading
import time
from contextlib import closing
from dataclasses import dataclass
from email import policy
from email.message import EmailMessage
from urllib.parse import quote

import httpx

from openjarvis.connectors import chat_sources, gmail, oauth
from openjarvis.tools.connected_search import current_grants

SCOPES = (oauth.GMAIL_READONLY, "https://www.googleapis.com/auth/gmail.compose")
EXPIRED = "This preview expired or access changed. Ask Friday to check again."
_UNSAFE = re.compile(r"[\x00-\x1f\x7f\u202a-\u202e\u2066-\u2069]")
_ID = re.compile(r"[a-zA-Z0-9_-]{1,128}")


class ReplyError(Exception):
    """Only locally written explanations reach the client."""


def _address(value):
    if not value or len(value) > 320 or _UNSAFE.search(value):
        raise ValueError
    parsed = policy.default.header_factory("To", value)
    if parsed.defects or len(parsed.addresses) != 1:
        raise ValueError
    address = parsed.addresses[0].addr_spec
    if not re.fullmatch(r"[\w.+%-]+@[\w.-]+\.[A-Za-z]{2,63}", address, re.ASCII):
        raise ValueError
    return address


@dataclass(frozen=True)
class Target:
    account: str
    recipient: str
    subject: str
    thread: str
    source: str
    message_id: str

    def public(self):
        return {
            "account": self.account,
            "recipient": self.recipient,
            "subject": self.subject,
            "thread": self.thread,
            "link": "https://mail.google.com/mail/?authuser="
            + quote(self.account, safe="")
            + "#all/"
            + self.thread,
        }


def target(meta, account):
    try:
        sender = _address(meta["author"])
        recipient = _address(meta.get("reply_to") or meta["author"])
        title = meta["title"]
        thread = (meta.get("thread_id") or "").removeprefix("gmail:")
        source = meta["source_id"]
        if (
            not title
            or len(title) > 300
            or _UNSAFE.search(title)
            or not _ID.fullmatch(source)
            or not _ID.fullmatch(thread or source)
            or sender.casefold() == account.casefold()
            or recipient.casefold() == account.casefold()
            or set(meta.get("labels") or []) & {"DRAFT", "TRASH", "SENT", "SPAM"}
        ):
            return None
        return Target(
            _address(account),
            recipient,
            title,
            thread or source,
            source,
            meta.get("rfc_message_id") or "",
        )
    except (KeyError, ValueError, TypeError, AttributeError, IndexError):
        return None


def _preflight(token, chosen, selection):
    """Check the live parent and headers against the exact synced preview."""
    result = httpx.get(
        f"{gmail._GMAIL_API_BASE}/messages/{chosen.source}",
        params={"format": "metadata"},
        headers={"Authorization": "Bearer " + token},
        timeout=10,
        follow_redirects=False,
        trust_env=False,
    )
    result.raise_for_status()
    parent = result.json()
    headers = parent["payload"]["headers"]

    def header(name):
        values = [h["value"] for h in headers if h["name"].lower() == name]
        if len(values) > 1:
            raise ValueError
        return values[0] if values else ""

    live = target(
        {
            "author": header("from"),
            "reply_to": header("reply-to"),
            "title": header("subject"),
            "thread_id": parent["threadId"],
            "source_id": parent["id"],
            "rfc_message_id": header("message-id"),
            "labels": parent["labelIds"],
        },
        chosen.account,
    )
    if (
        live != chosen
        or not set(parent["labelIds"]).intersection(selection)
        or not re.fullmatch(r"<[^<>\s@]+@[^<>\s@]+>", chosen.message_id)
        or len(chosen.message_id) > 512
    ):
        raise ValueError


def _packet(chosen, body):
    message = EmailMessage(policy=policy.SMTP)
    message["To"] = chosen.recipient
    message["Subject"] = chosen.subject
    message["In-Reply-To"] = chosen.message_id
    message["References"] = chosen.message_id
    message.set_content(body)
    raw = base64.urlsafe_b64encode(message.as_bytes()).decode("ascii")
    return {"message": {"threadId": chosen.thread, "raw": raw}}


def _journal(operation, fingerprint, status=""):
    # Commit the reservation before the non-idempotent POST. A lost response
    # or a crash is ambiguous, so never replay it, even after a restart.
    path = oauth._CONNECTORS_DIR / "reply-attempts.db"
    with closing(sqlite3.connect(path)) as db, db:
        db.execute(
            "CREATE TABLE IF NOT EXISTS attempts "
            "(op TEXT PRIMARY KEY, fingerprint TEXT, state TEXT)"
        )
        if status:
            db.execute(
                "UPDATE attempts SET state=? WHERE op=? AND fingerprint=?",
                (status, operation, fingerprint),
            )
            return status
        if db.execute(
            "INSERT OR IGNORE INTO attempts VALUES (?, ?, 'unknown')",
            (operation, fingerprint),
        ).rowcount:
            return ""
        previous, outcome = db.execute(
            "SELECT fingerprint, state FROM attempts WHERE op=?", (operation,)
        ).fetchone()
        if previous != fingerprint:
            raise ReplyError(
                "This request already attempted a different draft. Check Gmail."
            )
        return outcome


@dataclass
class Preview:
    binding: object
    grants: dict
    options: list
    operation: str
    deadline: float
    status: str = "pending"
    fingerprint: str = ""
    approved: dict | None = None


class ReplyReviews:
    def __init__(self, executor):
        self.executor = executor
        self.lock = threading.RLock()
        self.previews = {}
        self.grant = None

    def allow(self, tokens, link):
        token = oauth.require_access_token(tokens)
        if set(tokens["scope"].split()) != set(SCOPES):
            raise ValueError
        account = chat_sources.gmail_account(token)
        with self.lock:
            state = chat_sources.state("gmail")
            lifetime = min(int(tokens["expires_in"]), 3600) - 30
            if (
                not state.get("synced_at")
                or state["account"] != account
                or state["link"] != link
                or lifetime <= 0
            ):
                raise ValueError
            self.grant = (link, time.monotonic() + lifetime, token)

    def revoke(self):
        with self.lock:
            self.grant = None

    def enabled(self):
        with self.lock:
            if not self.grant:
                return False
            state = chat_sources.state("gmail")
            link, end, _ = self.grant
            if (
                not state.get("synced_at")
                or state.get("link") != link
                or time.monotonic() >= end
            ):
                self.grant = None
                return False
            return not self.executor.catalog.denied(
                "gmail_create_draft", ["network:fetch", "memory:write"]
            )

    def offer(self, binding, grants, options):
        now = time.monotonic()
        key = self.executor._request_id or secrets.token_hex(24)
        operation = hashlib.sha256(key.encode()).hexdigest()
        with self.lock:
            for token, old in list(self.previews.items()):
                if old.deadline <= now:
                    del self.previews[token]
                elif old.operation == operation and old.status != "pending":
                    raise ReplyError(
                        "A reply was already reviewed. Check the original preview."
                    )
                elif old.operation == operation:
                    del self.previews[token]
            if len(self.previews) >= 64:
                raise ReplyError("Too many open replies. Discard a preview first.")
            token = secrets.token_urlsafe(24)
            self.previews[token] = Preview(
                binding, grants, options, operation, now + 900
            )
            return token

    def _current(self, token):
        preview = self.previews.get(token)
        if (
            not preview
            or time.monotonic() >= preview.deadline
            or not current_grants(self.executor, preview.binding, preview.grants)
        ):
            self.previews.pop(token, None)
            raise ReplyError(EXPIRED)
        return preview

    def view(self, token):
        with self.lock:
            p = self._current(token)
            return {
                "status": p.status,
                "can_save": self.enabled(),
                "options": [p.approved]
                if p.approved
                else [{**dest.public(), "body": body} for dest, body in p.options],
            }

    def discard(self, token):
        with self.lock:
            preview = self.previews.get(token)
            if preview and preview.status not in ("pending", "checking", "local"):
                raise ReplyError("Saving already started. Check Gmail Drafts.")
            self.previews.pop(token, None)

    def decide(self, token, decision):
        with self.lock:
            p = self._current(token)
            if not decision.approved or decision.index >= len(p.options):
                raise ReplyError("Review a single reply and approve it first.")
            chosen = p.options[decision.index][0]
            if decision.destination != chosen.public():
                raise ReplyError("The destination changed. Review the original reply.")
            body = decision.body
            if not body.strip() or _UNSAFE.search(body.replace("\n", "")):
                raise ReplyError("Use plain text in the reply.")
            approved = {**chosen.public(), "body": body}
            digest = hashlib.sha256(
                json.dumps([decision.action, approved]).encode()
            ).hexdigest()
            if p.status != "pending":
                if p.fingerprint == digest:
                    return self.view(token)
                raise ReplyError("This reply was already reviewed. Check its status.")
            p.fingerprint = digest
            if decision.action == "local":
                p.status, p.approved = "local", approved
                return self.view(token)
            if not self.enabled():
                raise ReplyError(
                    "Enable Gmail draft saving in Data Sources and review again."
                )
            grant = self.grant
            p.status = "checking"

        try:
            _preflight(grant[2], chosen, p.grants["gmail"]["selection"])
            packet = _packet(chosen, body)
            with self.lock:
                if (
                    self._current(token) is not p
                    or not self.enabled()
                    or self.grant is not grant
                ):
                    raise ReplyError(EXPIRED)
                prior = _journal(p.operation, digest)
                p.approved = approved
                p.status = prior or "saving"
                if prior:
                    return self.view(token)
        except Exception as exc:
            with self.lock:
                if p.status == "checking":
                    p.status = "pending"
            if isinstance(exc, ReplyError):
                raise
            raise ReplyError(
                "Could not verify the original email. Sync and review again."
            ) from None

        status = "unknown"
        try:
            response = httpx.post(
                gmail._GMAIL_API_BASE + "/drafts",
                json=packet,
                headers={"Authorization": "Bearer " + grant[2]},
                timeout=15,
                follow_redirects=False,
                trust_env=False,
            )
            if response.status_code in (200, 201) and response.json().get("id"):
                status = "saved"
            elif response.status_code in (400, 401, 403, 404, 422):
                status = "rejected"
            _journal(p.operation, digest, status)
        except Exception:
            # The provider may have committed the write. No automatic retries.
            pass
        with self.lock:
            p.status = status
            return self.view(token)
