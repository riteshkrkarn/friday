"""Prepaid public gateways. Store whole plan tokens or millionths of a rupee."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from decimal import ROUND_CEILING, Decimal, InvalidOperation

DAY = 86400
INR = 1_000_000
IST = timezone(timedelta(hours=5, minutes=30))
# FreeModel's local 30-day window requires no knowledge of the signup date.
# Sarvam has no renewal. A zero budget disables the corresponding adapter.
CAPS = {
    "nabh": {"rpm": 5, "rpd": 500, "monthly_inr": 50},
    "freemodel": {"rpm": 30, "tpm": 400_000, "plan_tokens": 1_000_000},
    "sarvam": {"rpm": 50, "lifetime_inr": 100},
}
PUBLIC_PROVIDERS = ("vaaya", *CAPS)
PUBLIC_PREFIXES = tuple(f"{p}/" for p in PUBLIC_PROVIDERS)
BUDGETED = ("cloudflare", *PUBLIC_PROVIDERS)
# https://docs.sarvam.ai/api/getting-started/pricing
# Two introductory prices are only guaranteed through December 2026.
INTRO_END = datetime(2027, 1, 1, tzinfo=IST).timestamp()
INTRO_MODELS = {"sarvam/sarvam-105b", "sarvam/deepseekv4.1-flash-1214"}
SARVAM_RATES = {
    "sarvam/sarvam-105b": (10, 25),
    "sarvam/deepseekv4.1-flash-1214": (14, 55),
    "sarvam/qwen38-27b": (18, 230),
}


def rates_current(model, now):
    return model not in INTRO_MODELS or now < INTRO_END


def enabled(provider, rule):
    fields = ("rpm", "tpd") if provider == "vaaya" else CAPS[provider]
    return all(rule.get(field, 0) > 0 for field in fields)


def validate(limits):
    for provider, caps in CAPS.items():
        rule = limits.get(provider, {})
        for field, ceiling in caps.items():
            value = rule.get(field, 0)
            if type(value) is not int or not 0 <= value <= ceiling:
                raise ValueError(f"{provider} {field} must be 0 to {ceiling}")


def charge(model, inputs, outputs):
    if model.startswith("nabh/"):
        # Round up to the next 0.01 credit per request, as on Nabh's wallet.
        return ((10 * inputs + 30 * outputs + 9999) // 10000) * 10000
    if model.startswith("freemodel/"):
        # Use the higher documented Astra multiplier (4x input, 20x output).
        # Counting reasoning at the full output rate is conservative.
        if model == "freemodel/gpt-6.2-astra":
            return 4 * inputs + 20 * outputs
        return inputs + outputs
    input_rate, output_rate = SARVAM_RATES[model]
    return inputs * input_rate + outputs * output_rate


def amount(value, scale=INR):
    try:
        n = Decimal(str(value)) * scale
        if n.is_finite() and 0 <= n < 10**15:
            return int(n.to_integral_value(rounding=ROUND_CEILING))
    except (InvalidOperation, ValueError):
        pass
    return None


def window(provider, rule, now):
    if provider == "nabh":
        month = datetime.fromtimestamp(now, IST).replace(
            day=1, hour=0, minute=0, second=0, microsecond=0
        )
        end = (month + timedelta(days=32)).replace(day=1)
        return rule["monthly_inr"] * INR, month.timestamp(), end.timestamp()
    if provider == "freemodel":
        return rule["plan_tokens"], now - 30 * DAY, None
    return rule["lifetime_inr"] * INR, 0, None


def summary(db, account, rule, now, *, exists=True):
    provider = account.partition("/")[0]
    cap, start, reset = window(provider, rule, now)
    rolling = provider == "freemodel"
    scale = 1 if rolling else INR
    used = held = 0
    observed = None
    by_model = {}
    if exists:
        rows = db.execute(
            "SELECT model,at,units,held,balance FROM gateway_spend "
            "WHERE account=? AND at>=? ORDER BY id DESC",
            (account, start),
        )
        for model, at, units, pending, balance in rows:
            if rolling and at <= start:
                continue
            if rolling and units:
                reset = at + 30 * DAY
            if observed is None and balance is not None:
                # FreeModel's allowance may renew or be claimed independently
                # of our window. Refresh a low observation after one hour.
                if not rolling or now - at < 3600:
                    observed = max(0, balance - used)
            used += units
            if pending:
                held += units
            by_model[model] = by_model.get(model, 0) + units
    remaining = max(0, cap - used)
    if observed is not None:
        remaining = min(remaining, observed)
    return dict(
        unit="tokens" if rolling else "INR",
        limit=cap / scale,
        used=used / scale,
        held=held / scale,
        remaining=remaining / scale,
        reset_at=reset,
        models={m: n / scale for m, n in by_model.items()},
    )


def reserve(db, account, rule, model, now, seq, inputs, output):
    from friday.engine.quotas import Limited

    provider = account.partition("/")[0]
    if not enabled(provider, rule) or not rates_current(model, now):
        raise Limited(None)
    if inputs < 0 or output < 0:
        raise ValueError("Invalid gateway token reservation")
    db.execute("""CREATE TABLE IF NOT EXISTS gateway_spend(
        id INTEGER PRIMARY KEY, account TEXT, model TEXT, at REAL,
        units INTEGER, held INTEGER, balance INTEGER)""")
    db.execute("CREATE INDEX IF NOT EXISTS spend_window ON gateway_spend(account,at)")
    if provider == "freemodel":
        active = db.execute(
            "SELECT count(*) FROM reservations WHERE account=? AND at>? "
            "AND failure IS NULL AND id!=?",
            (account, now - 300, seq),
        ).fetchone()[0]
        if active >= 3:
            raise Limited(1)
    state = summary(db, account, rule, now)
    cost = charge(model, inputs, output)
    scale = 1 if provider == "freemodel" else INR
    if cost > round(state["remaining"] * scale):
        raise Limited(state["reset_at"] - now if state["reset_at"] else None)
    db.execute(
        "INSERT INTO gateway_spend VALUES(?,?,?,?,?,1,NULL)",
        (seq, account, model, now, cost),
    )


def settle(db, reservation, status, usage):
    units = reservation.cost
    if status is not None and 400 <= status < 500:
        units = 0
    elif units is None and "input_tokens" in usage and "output_tokens" in usage:
        units = charge(reservation.name, usage["input_tokens"], usage["output_tokens"])
    balance = reservation.balance
    if balance is not None:
        # Older, unfinished requests may not be reflected by this response.
        pending = db.execute(
            "SELECT coalesce(sum(units),0) FROM gateway_spend "
            "WHERE account=? AND id<? AND held=1 AND at>?",
            (reservation.account, reservation.seq, reservation.quotas.clock() - 300),
        ).fetchone()[0]
        balance = max(0, balance - pending)
    db.execute(
        "UPDATE gateway_spend SET units=coalesce(?,units),held=?,balance=? WHERE id=?",
        (units, int(units is None), balance, reservation.seq),
    )
