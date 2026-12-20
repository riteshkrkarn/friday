"""Durable delivery receipts. A missing outcome never authorizes another send."""

import hashlib
import json
import sqlite3
from dataclasses import asdict

from openjarvis.reminders.service import DeliveryReport


class DeliveryConflict(ValueError):
    pass


def receipt(report: DeliveryReport):
    data = asdict(report)
    # Channel exceptions can contain addresses, credentials and message contents.
    data["failed_channels"] = {
        name: "not_configured" if why == "not_configured" else "unconfirmed"
        for name, why in report.failed_channels.items()
    }
    incomplete = "unconfirmed" in data["failed_channels"].values()
    data["status"] = (
        "skipped"
        if report.skipped
        else "unconfirmed"
        if not report.delivered_via
        else "partial"
        if incomplete
        else "delivered"
    )
    return data


def scheduled_activity(db: sqlite3.Connection) -> list[dict]:
    """Expose only scheduled receipts. Never return raw errors or reminder text."""
    if not db.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='scheduled_attempts'"
    ).fetchone():
        return []
    rows = db.execute("""SELECT a.job, a.day, d.outcome FROM scheduled_attempts a
                      JOIN reminder_deliveries d ON d.token=a.token
                      ORDER BY a.rowid DESC LIMIT 10""")
    activity = []
    for job, day, outcome in rows:
        record = json.loads(outcome) if outcome else {}
        status = record.get("status")
        if status not in ("skipped", "delivered", "partial"):
            status = "unconfirmed"
        activity.append(
            {
                "day": day,
                "rule_id": job.removeprefix("rule:") if job != "daily" else None,
                "status": status,
                "delivered_via": record.get("delivered_via", []),
                "unconfirmed": [
                    key
                    for key, value in record.get("failed_channels", {}).items()
                    if value == "unconfirmed"
                ],
            }
        )
    return activity


def deliver_once(path, key, parameters, deliver, *, scheduled=None):
    """Commit an exclusive claim before network I/O and record only the outcome."""
    token = hashlib.sha256(key.encode()).hexdigest()
    fingerprint = hashlib.sha256(
        json.dumps(parameters, sort_keys=True).encode()
    ).hexdigest()
    db = sqlite3.connect(path, timeout=5)
    try:
        with db:
            db.execute("""CREATE TABLE IF NOT EXISTS reminder_deliveries(
                token TEXT PRIMARY KEY, fingerprint TEXT NOT NULL, outcome TEXT
            )""")
            claimed = db.execute(
                "INSERT OR IGNORE INTO reminder_deliveries VALUES(?,?,NULL)",
                (token, fingerprint),
            ).rowcount
            if not claimed:
                previous, outcome = db.execute(
                    "SELECT fingerprint,outcome FROM reminder_deliveries WHERE token=?",
                    (token,),
                ).fetchone()
                if previous != fingerprint:
                    raise DeliveryConflict(
                        "This delivery key belongs to a different request."
                    )
                if not outcome:
                    raise DeliveryConflict(
                        "The prior delivery is in progress or unverified. "
                        "Check the channels before sending again."
                    )
                return {**json.loads(outcome), "reused": True}
            if scheduled:
                db.execute("""CREATE TABLE IF NOT EXISTS scheduled_attempts(
                    token TEXT PRIMARY KEY,job TEXT NOT NULL,day TEXT NOT NULL)""")
                db.execute(
                    "INSERT INTO scheduled_attempts VALUES(?,?,?)", (token, *scheduled)
                )
        result = deliver()
        with db:
            db.execute(
                "UPDATE reminder_deliveries SET outcome=? WHERE token=?",
                (json.dumps(result), token),
            )
        return {**result, "reused": False}
    finally:
        db.close()
