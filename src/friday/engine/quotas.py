"""Atomic, rolling free-tier reservations for the configured cloud providers."""

from __future__ import annotations

import math
import re
import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path

from friday.engine import credit_budget
from friday.engine.cancellation import raise_if_inference_cancelled

VAAYA_TPD = 200_000
VAAYA_RPM = 30


def vaaya_day_start(now):
    """Vaaya resets at midnight in India, including requests at exactly 00:00."""
    offset = 5 * 3600 + 30 * 60
    return (now + offset) // 86400 * 86400 - offset


class Limited(Exception):
    status_code = 429

    def __init__(self, seconds):
        self.retry_seconds = seconds
        super().__init__("No model quota available for this request")


def reset_seconds(value):
    """Groq uses compound durations like 2m59.56s."""
    if not isinstance(value, str) or not re.fullmatch(
        r"(?:\d+(?:\.\d+)?(?:ms|[dhms]))+", value
    ):
        return 0
    units = {"ms": 0.001, "s": 1, "m": 60, "h": 3600, "d": 86400}
    delay = sum(
        float(n) * units[unit]
        for n, unit in re.findall(r"(\d+(?:\.\d+)?)(ms|[dhms])", value)
    )
    return delay if math.isfinite(delay) else 0


def _balance_unit(unit, scope):
    """Qualify a header counter without changing the shared ledger's primary key."""
    return f"{unit}:{scope}" if scope else unit


class Quotas:
    """A profile can share a provider account across models and processes."""

    def __init__(self, path, limits, clock=time.time):
        self.path = Path(path).expanduser()
        self.limits = limits
        self.clock = clock
        for rule in limits.values():
            if not isinstance(rule, dict) or any(
                type(rule.get(key, 0)) is not int or rule.get(key, 0) < 0
                for key in (
                    "rpm",
                    "rpd",
                    "tpm",
                    "tpd",
                    "chat_reserve",
                    "context_window",
                )
            ):
                raise ValueError("Provider limits must be nonnegative integers")
        credit_budget.validate(limits)
        vaaya = limits.get("vaaya", {})
        if vaaya.get("rpm", 0) > VAAYA_RPM or vaaya.get("tpd", 0) > VAAYA_TPD:
            raise ValueError("Vaaya free limits cannot exceed 30 RPM or 200000 TPD")
        self.groq_per_model = limits.get("groq", {}).get("per_model", False)
        if not isinstance(self.groq_per_model, bool):
            raise ValueError("Groq per_model must be a boolean")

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
                db.execute("""CREATE TABLE IF NOT EXISTS balances(
                    account TEXT, unit TEXT, remaining INTEGER, until REAL, seq INTEGER,
                    PRIMARY KEY(account,unit))""")
                yield db
        finally:
            db.close()

    def account(self, provider):
        label = self.limits.get(provider, {}).get("account", "default")
        return f"{provider}/{label}"

    def rules(self, provider, name):
        """Return the account-wide and model-specific admission rules."""
        shared = self.limits.get(provider, {})
        model_rule = self.limits.get(name, {})
        if provider == "groq" and self.groq_per_model:
            return {}, {**shared, **model_rule}
        return shared, model_rule

    @staticmethod
    def forecasts(db, account, scope, now):
        """Provider headroom after accounting for newer local reservations."""
        requests = _balance_unit("requests", scope)
        for unit, remaining, until, seq in db.execute(
            "SELECT unit,remaining,until,seq FROM balances "
            "WHERE account=? AND unit IN (?,?) AND until>?",
            (account, requests, _balance_unit("tokens", scope), now),
        ):
            # Newer sends may not have reported their usage yet. Their reserved
            # input + output ceiling is replaced by actuals on completion.
            count, used = db.execute(
                "SELECT count(*),coalesce(sum(tokens),0) FROM reservations "
                "WHERE account=? AND id>? AND (?='' OR model=?)",
                (account, seq, scope, scope),
            ).fetchone()
            if unit == requests:
                yield "requests", max(0, remaining - count), until
            else:
                yield "tokens", max(0, remaining - used), until

    def token_headroom(self, provider, name):
        """Advisory input + output allowance. reserve() still decides atomically."""
        account = self.account(provider)
        shared, model = self.rules(provider, name)
        scope = name if provider == "groq" and self.groq_per_model else ""
        with self.transaction() as db:
            now = self.clock()
            sizes = [
                n
                for unit, n, _ in self.forecasts(db, account, scope, now)
                if unit == "tokens"
            ]
            for key, rule in (("", shared), (name, model)):
                for field, seconds in (("tpm", 60), ("tpd", 86400)):
                    if limit := rule.get(field):
                        start = now - seconds
                        if provider == "vaaya" and field == "tpd":
                            start = math.nextafter(vaaya_day_start(now), -math.inf)
                        used = db.execute(
                            "SELECT coalesce(sum(tokens),0) FROM reservations "
                            "WHERE account=? AND (?='' OR model=?) AND at>?",
                            (account, key, key, start),
                        ).fetchone()[0]
                        sizes.append(max(0, limit - used))
        return min(sizes, default=None)

    def reserve(self, provider, model, tokens, *, background=False, output=0):
        if provider not in ("groq", "nvidia", *credit_budget.PUBLIC_PROVIDERS):
            return None
        name = model
        if provider in ("groq", *credit_budget.PUBLIC_PROVIDERS):
            name = provider + "/" + model.removeprefix(provider + "/")
        if provider not in self.limits and name not in self.limits:
            if provider in credit_budget.CAPS:
                raise Limited(None)
            return None
        raise_if_inference_cancelled()
        account = self.account(provider)
        shared, model_rule = self.rules(provider, name)
        scope = name if provider == "groq" and self.groq_per_model else ""
        # Keep account and model identities stable so existing reservations
        # still count after switching between shared and per-model rules.
        with self.transaction() as db:
            now = self.clock()
            db.execute("DELETE FROM reservations WHERE at <= ?", (now - 86400,))
            db.execute("DELETE FROM cooldowns WHERE until <= ?", (now,))
            until = db.execute(
                "SELECT max(until) FROM cooldowns WHERE account=? AND model IN (?,?)",
                (account, scope, name),
            ).fetchone()[0]
            if until:
                raise Limited(until - now)
            db.execute("DELETE FROM balances WHERE until <= ?", (now,))
            wait = 0
            for unit, remaining, reset in self.forecasts(db, account, scope, now):
                if (1 if unit == "requests" else tokens) > remaining:
                    wait = max(wait, reset - now)
            for key, rule in (("", shared), (name, model_rule)):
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
                    fixed_day = provider == "vaaya" and window == 86400
                    for at, used in rows:
                        expiry = (
                            vaaya_day_start(at) + 86400 if fixed_day else at + window
                        )
                        if expiry <= now:
                            break
                        remaining -= used if field.startswith("t") else 1
                        if remaining < 0:
                            wait = max(wait, expiry - now)
                            break
            if wait:
                raise Limited(wait)
            raise_if_inference_cancelled()
            seq = db.execute(
                "INSERT INTO reservations(account,model,at,tokens) VALUES(?,?,?,?)",
                (account, name, now, tokens),
            ).lastrowid
            if provider in credit_budget.CAPS:
                credit_budget.reserve(
                    db, account, shared, name, now, seq, tokens - output, output
                )
        return Reservation(self, account, name, seq, scope)


class Reservation:
    def __init__(self, quotas, account, name, seq, scope):
        self.quotas, self.account, self.name, self.seq = quotas, account, name, seq
        self.scope = scope
        self.reset = 0
        self.balances = {}
        self.provider = account.partition("/")[0]
        self.cost = self.balance = None

    def observe_headers(self, headers):
        if self.provider == "nabh":
            self.balance = credit_budget.amount(headers.get("x-balance-inr"))
        self.retry_after = headers.get("retry-after")
        if self.provider == "freemodel":
            # This is the plan balance. The TPM limit is separate.
            self.balance = credit_budget.amount(
                headers.get("x-ratelimit-remaining-tokens"), scale=1
            )
            return
        for unit in ("requests", "tokens"):
            value = headers.get("x-ratelimit-remaining-" + unit)
            delay = reset_seconds(headers.get("x-ratelimit-reset-" + unit))
            if not isinstance(value, str) or not re.fullmatch(r"[0-9]{1,18}", value):
                continue
            if int(value) == 0:
                self.reset = max(self.reset, delay)
            if 0 < delay <= 86400:
                self.balances[unit] = (int(value), self.quotas.clock() + delay)

    def _save_balances(self, db, now):
        if not self.balances:
            return
        # Overlapping older requests might still reach the provider. Hold
        # their reserved cost until a newer observation or the reset.
        pending, reserved = db.execute(
            "SELECT count(*),coalesce(sum(tokens),0) FROM reservations "
            "WHERE account=? AND id<? AND failure IS NULL AND (?='' OR model=?)",
            (self.account, self.seq, self.scope, self.scope),
        ).fetchone()
        for unit, (remaining, until) in self.balances.items():
            if until <= now:
                continue
            available = remaining - (pending if unit == "requests" else reserved)
            # A late response must not restore capacity already consumed.
            db.execute(
                "INSERT INTO balances VALUES(?,?,?,?,?) "
                "ON CONFLICT(account,unit) DO UPDATE SET "
                "remaining=excluded.remaining,until=excluded.until,seq=excluded.seq "
                "WHERE excluded.seq > balances.seq",
                (
                    self.account,
                    _balance_unit(unit, self.scope),
                    max(0, available),
                    until,
                    self.seq,
                ),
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
            if self.provider in credit_budget.CAPS:
                credit_budget.settle(db, self, status, usage)
            if status is not None and 200 <= status < 300:
                self._save_balances(db, now)
            elif status == 429:
                # A refusal can confirm exhaustion, never restore headroom.
                self.balances = {k: v for k, v in self.balances.items() if v[0] == 0}
                self._save_balances(db, now)
            pause = self.reset
            scope = self.scope
            if status == 402 and self.provider in credit_budget.CAPS:
                pause = 3600
            elif status == 429:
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
