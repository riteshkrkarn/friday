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


def deliver_once(path, key, parameters, deliver):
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
        result = deliver()
        with db:
            db.execute(
                "UPDATE reminder_deliveries SET outcome=? WHERE token=?",
                (json.dumps(result), token),
            )
        return {**result, "reused": False}
    finally:
        db.close()
