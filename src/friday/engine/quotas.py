"""Atomic, rolling free-tier reservations for the configured cloud providers."""

from __future__ import annotations

import math
import re
import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path

from friday.engine.cancellation import raise_if_inference_cancelled


class Limited(Exception):
    status_code = 429

    def __init__(self, seconds):
        self.retry_seconds = seconds
        super().__init__("No model quota available for this request")


def reset_seconds(value):
    """Groq uses compound durations like 2m59.56s."""
    if not value or not re.fullmatch(r"(?:\d+(?:\.\d+)?[dhms])+", value):
        return 0
    units = {"s": 1, "m": 60, "h": 3600, "d": 86400}
    delay = sum(
        float(n) * units[unit]
        for n, unit in re.findall(r"(\d+(?:\.\d+)?)([dhms])", value)
    )
    return delay if math.isfinite(delay) else 0


class Quotas:
    """A profile can share a provider account across models and processes."""

    def __init__(self, path, limits, clock=time.time):
        self.path = Path(path).expanduser()
        self.limits = limits
        self.clock = clock
        for rule in limits.values():
            if not isinstance(rule, dict) or any(
                type(rule.get(key, 0)) is not int or rule.get(key, 0) < 0
                for key in ("rpm", "rpd", "tpm", "tpd", "chat_reserve")
            ):
                raise ValueError("Provider limits must be nonnegative integers")

    @contextmanager
    def transaction(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        db = sqlite3.connect(self.path, timeout=1)
        try:
            with db:
                db.execute("BEGIN IMMEDIATE")
                db.execute("""CREATE TABLE IF NOT EXISTS reservations(
                    id INTEGER PRIMARY KEY AUTOINCREMENT, account TEXT, model TEXT,
                    at REAL, tokens INTEGER, failure INTEGER)""")
                db.execute("""CREATE INDEX IF NOT EXISTS account_time
                    ON reservations(account, at)""")
                db.execute("""CREATE TABLE IF NOT EXISTS cooldowns(
                    account TEXT, model TEXT, until REAL,
                    PRIMARY KEY(account,model))""")
                yield db
        finally:
            db.close()

    def reserve(self, provider, model, tokens, *, background=False):
        if provider not in ("groq", "nvidia"):
            return None
        name = "groq/" + model.removeprefix("groq/") if provider == "groq" else model
        if provider not in self.limits and name not in self.limits:
            return None
        raise_if_inference_cancelled()
        shared = self.limits.get(provider, {})
        account = provider + "/" + str(shared.get("account", "default"))
        with self.transaction() as db:
            now = self.clock()
            db.execute("DELETE FROM reservations WHERE at <= ?", (now - 86400,))
            db.execute("DELETE FROM cooldowns WHERE until <= ?", (now,))
            until = db.execute(
                "SELECT max(until) FROM cooldowns WHERE account=? AND model IN ('',?)",
                (account, name),
            ).fetchone()[0]
            if until:
                raise Limited(until - now)
            wait = 0
            for key, rule in (("", shared), (name, self.limits.get(name, {}))):
                if not rule:
                    continue
                rows = db.execute(
                    "SELECT at,tokens FROM reservations WHERE account=? "
                    "AND (?='' OR model=?) ORDER BY at DESC",
                    (account, key, key),
                ).fetchall()
                for field, window, amount in (
                    ("rpm", 60, 1),
                    ("rpd", 86400, 1),
                    ("tpm", 60, tokens),
                    ("tpd", 86400, tokens),
                ):
                    limit = rule.get(field, 0)
                    if not limit:
                        continue
                    if background and field == "rpm":
                        limit -= min(limit - 1, rule.get("chat_reserve", 0))
                    if amount > limit:
                        # Waiting will never make this particular payload fit.
                        raise Limited(None)
                    remaining = limit - amount
                    for at, used in rows:
                        if at <= now - window:
                            break
                        remaining -= used if field.startswith("t") else 1
                        if remaining < 0:
                            wait = max(wait, at + window - now)
                            break
            if wait:
                raise Limited(wait)
            raise_if_inference_cancelled()
            seq = db.execute(
                "INSERT INTO reservations(account,model,at,tokens) VALUES(?,?,?,?)",
                (account, name, now, tokens),
            ).lastrowid
        return Reservation(self, account, name, seq)


class Reservation:
    def __init__(self, quotas, account, name, seq):
        self.quotas, self.account, self.name, self.seq = quotas, account, name, seq
        self.reset = 0

    def observe_headers(self, headers):
        self.retry_after = headers.get("retry-after")
        for unit in ("requests", "tokens"):
            if headers.get("x-ratelimit-remaining-" + unit) == "0":
                self.reset = max(
                    self.reset, reset_seconds(headers.get("x-ratelimit-reset-" + unit))
                )

    def finish(self, status, usage, *, cached=0, delay=None, failed=False):
        tokens = None
        if "input_tokens" in usage and "output_tokens" in usage:
            tokens = usage["input_tokens"] + usage["output_tokens"]
            if self.account.startswith("groq/"):
                tokens -= min(cached, usage["input_tokens"])
        elif status is not None and 400 <= status < 500:
            tokens = 0
        with self.quotas.transaction() as db:
            now = self.quotas.clock()
            transient = (status is None and failed) or (
                status is not None and status >= 500
            )
            db.execute(
                "UPDATE reservations SET tokens=coalesce(?,tokens),failure=? "
                "WHERE id=?",
                (tokens, int(transient), self.seq),
            )
            pause = self.reset
            scope = ""
            if status == 429:
                if delay is None and getattr(self, "retry_after", None):
                    from friday.engine.recovery import parse_delay

                    delay = parse_delay(self.retry_after)
                pause = max(pause, delay if delay and math.isfinite(delay) else 5)
            elif transient or status in (404, 410):
                scope = self.name
                failures = db.execute(
                    "SELECT failure FROM reservations WHERE account=? AND model=? "
                    "AND at>? ORDER BY id DESC LIMIT 3",
                    (self.account, self.name, now - 60),
                ).fetchall()
                if status in (404, 410) or failures == [(1,)] * 3:
                    pause = max(pause, 30)
                if delay and math.isfinite(delay):
                    pause = max(pause, delay)
            if pause:
                db.execute(
                    "INSERT INTO cooldowns VALUES(?,?,?) ON CONFLICT(account,model) "
                    "DO UPDATE SET until=max(until,excluded.until)",
                    (self.account, scope, now + pause),
                )
