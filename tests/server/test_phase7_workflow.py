"""Walk from behavior to a scheduled outcome, with no real provider calls."""

from datetime import datetime, timedelta
from unittest.mock import Mock

from fastapi.testclient import TestClient

from openjarvis.reminders.scheduler import DailyReminderScheduler
from openjarvis.reminders.service import DeliveryReport
from tests.server.test_phase6_reports import ask
from tests.server.test_phase6_stores import friday


def test_student_routine_from_chat_through_review_restart_and_stop(tmp_path):
    path = tmp_path / "internship.db"
    app, engine = friday(path)
    url = "/v1/repetitions/assistance"
    tomorrow = datetime.now().replace(
        hour=8, minute=0, second=0, microsecond=0
    ) + timedelta(days=1)
    times = [tomorrow]
    send = Mock(
        return_value=DeliveryReport(
            delivered_via=["web"], failed_channels={"telegram": "PRIVATE"}
        )
    )

    def poll():
        # Simulate a restart on every poll.
        job = DailyReminderScheduler(
            db_path=str(path), clock=lambda: times[0], deliver=send
        )
        return job.check_accepted_rules()

    with TestClient(app) as c:
        for key in ("a", "a", "b", "c"):
            ask(c, "Show my morning brief.", request_id=key)
        (card,) = c.get(url).json()["suggestions"]
        assert (
            card["kind"] == "routine" and "3 morning brief requests" in card["reason"]
        )
        assert poll() == 0 and not send.called
        (rule,) = c.get("/v1/repetitions/rules").json()["rules"]
        assert rule["id"] == card["source_id"] and not rule["confirmed"]
        decision = "/v1/repetitions/rules/" + rule["id"] + "/decide"
        change = {
            "decision": "change",
            "updated_schedule": "0 8 * * *",
            "version": rule["created_at"],
        }
        approved = c.post(decision, json=change).json()
        assert approved["confirmed"] and approved["supported"]
        c.patch(
            url, json={"version": 0, "quiet_start": "22:00", "quiet_end": "09:00"}
        ).raise_for_status()
        assert not c.get(url).json()["suggestions"]
    engine.generate.assert_not_called()

    assert poll() == 0 and not send.called
    times[0] = tomorrow.replace(hour=9)
    assert poll() == 1
    assert poll() == 0
    with TestClient(friday(path)[0]) as c:
        (entry,) = c.get(url).json()["activity"]
        assert entry["status"] == "partial" and entry["delivered_via"] == ["web"]
        assert entry["rule_id"] == rule["id"] and entry["unconfirmed"] == ["telegram"]
        assert "PRIVATE" not in str(entry)
        c.post(
            decision, json={"decision": "reject", "version": approved["decided_at"]}
        ).raise_for_status()
        assert c.post(decision, json=change).status_code == 409
        for key in ("d", "e", "f"):
            ask(c, "Show my morning brief.", request_id=key)
        assert not c.get(url).json()["suggestions"]
    times[0] += timedelta(days=1)
    assert poll() == 0
    send.assert_called_once()
