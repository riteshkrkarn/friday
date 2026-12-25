"""Read the active profile's admission ledger without sending provider requests."""

from __future__ import annotations

import os
import re
import sqlite3
from collections import defaultdict
from contextlib import closing

from friday.core.ai_metering import _label
from friday.engine import credit_budget
from friday.engine.cloudflare import _DAY, _MICRO, NeuronBudget
from friday.engine.cloudflare_models import CHAT_MODELS
from friday.engine.multi import fallback_router
from friday.engine.public_chat import CONTEXTS, MAINTENANCE
from friday.engine.quotas import vaaya_day_start
from friday.engine.vaaya import CHAT_MODELS as VAAYA_MODELS


def _models(ai, provider, router):
    """Include idle routes, manual models and the last discovered NIM catalog."""
    names = [entry.model for entry in ai.fallbacks if entry.provider == provider]
    roles = {name: "Fallback" for name in names}
    if provider == "cloudflare":
        names.extend(CHAT_MODELS)
    elif provider == "vaaya":
        names.extend(VAAYA_MODELS)
    elif provider in credit_budget.CAPS:
        names.extend(m for m in CONTEXTS if m.startswith(provider + "/"))
        roles.update({m: "Maintenance" for m in MAINTENANCE if m in names})
    elif router:
        if provider == "groq":
            names.extend(
                m for m in router.cached_models("cloud") if m.startswith("groq/")
            )
        else:
            names.extend(router.cached_models("nim"))
    for name, role in (
        (ai.background_model, "Background"),
        (ai.background_reasoning_model, "Reasoning"),
        (ai.background_extraction_model, "Quick Capture"),
        (ai.verification_model, "Verification"),
        (ai.default_model, "Primary"),
    ):
        if name and (name in names or name.startswith(provider + "/")):
            roles[name] = role
            names.append(name)
    ordered = sorted(
        dict.fromkeys(names), key=lambda m: (m not in roles, m != ai.default_model)
    )
    return {m: roles.get(m, "Manual") for m in ordered if _label(m, "")}


def _windows(rows, rule, day_start=None):
    """Minute windows always roll. Vaaya daily counters use the IST date."""
    metrics = {}
    for key, seconds in (("rpm", 60), ("tpm", 60), ("rpd", _DAY), ("tpd", _DAY)):
        fixed = seconds == _DAY and day_start is not None
        entries = [
            (age, at, 1 if key.startswith("r") else tokens)
            for age, at, tokens in rows
            if (at >= day_start if fixed else age < seconds)
            and (key.startswith("r") or tokens)
        ]
        used = sum(n for _, _, n in entries)
        limit = rule.get(key) or None
        metrics[key] = {
            "used": used,
            "limit": limit,
            "remaining": max(0, limit - used) if limit else None,
            "next_at": entries[0][1] + seconds if entries else None,
            "reset_at": entries[-1][1] + seconds if entries else None,
        }
        if fixed and (limit or entries):
            metrics[key]["reset_at"] = metrics[key]["next_at"] = day_start + _DAY
    return metrics


def _rolling(db, tables, now, quotas, provider, names):
    if provider not in quotas.limits and not any(m in quotas.limits for m in names):
        return {"enabled": False, "models": []}
    account = quotas.account(provider)
    per_model = provider == "groq" and quotas.groq_per_model
    rows = defaultdict(list)
    if "reservations" in tables:
        for model, at, tokens in db.execute(
            "SELECT model,at,tokens FROM reservations WHERE account=? AND at>? "
            "ORDER BY at",
            (account, now - _DAY),
        ):
            if _label(model, ""):
                names.setdefault(model, "Recent")
                rows[model].append((now - at, at, tokens))
            rows[""].append((now - at, at, tokens))
    pauses = {}
    if "cooldowns" in tables:
        pauses = dict(
            db.execute(
                "SELECT model,until FROM cooldowns WHERE account=? AND until>?",
                (account, now),
            )
        )

    day_start = vaaya_day_start(now) if provider == "vaaya" else None

    def counters(name, rule):
        data = _windows(rows[name], rule, day_start)
        if "balances" in tables and bool(name) == per_model:
            for unit, remaining, until in quotas.forecasts(db, account, name, now):
                # Only Groq documents these window lengths. Leave NIM
                # counters separate from any custom local minute/day caps.
                if provider == "groq":
                    key = "rpd" if unit == "requests" else "tpm"
                    metric = data[key]
                    local = metric["remaining"]
                    metric["remaining"] = (
                        min(local, remaining) if local is not None else remaining
                    )
                    metric["provider_remaining"] = remaining
                    metric["provider_reset_at"] = until
                else:
                    data[unit] = {"remaining": remaining, "reset_at": until}
        return data

    models = []
    for name, role in names.items():
        _, rule = quotas.rules(provider, name)
        models.append(
            {
                "id": name,
                "role": role,
                "metrics": counters(name, rule),
                "cooldown_until": pauses.get(name),
            }
        )
    result = {"enabled": True, "models": models}
    if not per_model:
        result["shared"] = counters("", quotas.limits.get(provider, {}))
        result["cooldown_until"] = pauses.get("")
    return result


def _workers(db, tables, now, quotas, names):
    cap = quotas.limits.get("cloudflare", {}).get("neurons_per_day", 0)
    account = os.getenv("CLOUDFLARE_ACCOUNT_ID", "").strip().lower()
    if not cap or not re.fullmatch("[0-9a-f]{32}", account):
        return {"enabled": False, "models": []}
    day = int(now // _DAY)
    key = (NeuronBudget.account_key(account), day)
    total = 0
    if "cloudflare_neurons" in tables:
        row = db.execute(
            "SELECT used FROM cloudflare_neurons WHERE account=? AND day=?", key
        ).fetchone()
        total = row[0] if row else 0
    breakdown = {}
    if "cloudflare_model_neurons" in tables:
        for name, count, held, used in db.execute(
            "SELECT model,requests,held,used FROM cloudflare_model_neurons "
            "WHERE account=? AND day=?",
            key,
        ):
            breakdown[name] = (count, held, used)
    models = []
    attributed = 0
    for name, role in names.items():
        count, held, used = breakdown.get(name, (0, 0, 0))
        attributed += held + used
        models.append(
            {
                "id": name,
                "role": role,
                "requests": count,
                "held": held / _MICRO,
                "used": used / _MICRO,
            }
        )
    return {
        "enabled": True,
        "models": models,
        "shared": {
            "limit": cap,
            "used": total / _MICRO,
            "remaining": max(0, cap * _MICRO - total) / _MICRO,
            "unattributed": max(0, total - attributed) / _MICRO,
            "reset_at": (day + 1) * _DAY,
        },
    }


def quota_snapshot(quotas, ai, engine):
    if quotas is None or ai is None:
        return {"enabled": False}
    router = fallback_router(engine)
    # No BEGIN IMMEDIATE, DDL or cleanup on this path. A fresh profile
    # can show its configured limits before its first reservation.
    path = quotas.path
    try:
        path.stat()
    except FileNotFoundError:
        source = ":memory:"
    else:
        source = path.resolve().as_uri() + "?mode=ro"
    with closing(sqlite3.connect(source, uri=True, timeout=0.5)) as db:
        db.execute("BEGIN")
        tables = {
            r[0]
            for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")
        }
        now = quotas.clock()
        data = {"enabled": True, "as_of": now}
        providers = ("groq", "cloudflare", "nvidia", *credit_budget.PUBLIC_PROVIDERS)
        for provider in providers:
            if provider in credit_budget.PUBLIC_PROVIDERS:
                rule = quotas.limits.get(provider, {})
                if not (
                    credit_budget.enabled(provider, rule)
                    and os.getenv(provider.upper() + "_API_KEY", "").strip()
                ):
                    data[provider] = {"enabled": False, "models": []}
                    continue
            names = _models(ai, provider, router)
            if provider == "sarvam":
                for model in names:
                    if not credit_budget.rates_current(model, now):
                        names[model] = "Pricing expired"
            if provider == "cloudflare":
                data[provider] = _workers(db, tables, now, quotas, names)
            else:
                data[provider] = _rolling(db, tables, now, quotas, provider, names)
                if provider in credit_budget.CAPS:
                    data[provider]["budget"] = credit_budget.summary(
                        db, quotas.account(provider), quotas.limits[provider], now,
                        exists="gateway_spend" in tables,
                    )
        return data
