from datetime import datetime

from openjarvis.learning import repetition
from openjarvis.learning.repetition import RepetitionStore, track_chat_request
from openjarvis.tools.item_store import ItemStore


def test_recent_weekday_evidence_and_rejection_survive_restarts(tmp_path, monkeypatch):
    path = str(tmp_path / "items.db")

    def save(day):
        stamp = datetime.fromisoformat(day + "T10:00").astimezone().isoformat()
        monkeypatch.setattr(repetition, "_utc_now_iso", lambda: stamp)
        with ItemStore(path) as items:
            items.add_item("Private project", "project")

    for day in ["2026-10-05", "2026-12-07", "2026-12-14"]:
        save(day)
    with RepetitionStore(path) as db:
        assert not db.list_rules()
    save("2026-12-21")
    with RepetitionStore(path) as db:
        (rule,) = db.list_rules()
        assert rule.suggested_schedule == "0 9 * * 1"
        assert "Monday" in rule.proposal_text and not rule.confirmed
        assert rule.count == 3 and rule.supports_reminder()
        assert "Private project" not in str(db.list_rules())
        db.decide_rule(rule.id, "reject")
    for day in ["2027-03-01", "2027-03-08", "2027-03-15"]:
        save(day)
    with RepetitionStore(path) as db:
        assert [r.status for r in db.list_rules()] == ["rejected"]


def test_one_day_is_not_weekly_and_old_proposals_are_replaced(tmp_path, monkeypatch):
    path = str(tmp_path / "items.db")

    def ask(day):
        stamp = datetime.fromisoformat(day + "T10:00").astimezone().isoformat()
        monkeypatch.setattr(repetition, "_utc_now_iso", lambda: stamp)
        return track_chat_request("my morning brief", db_path=path)

    for _ in range(3):
        first = ask("2026-12-07")
    assert first.suggested_schedule == "0 9 * * *"
    for day in ["2027-03-01", "2027-03-08", "2027-03-15"]:
        second = ask(day)
    assert second.id != first.id and second.supports_brief_reminder()
    with RepetitionStore(path) as db:
        assert db.decide_rule(first.id, "accept") is None
        assert db.list_rules() == [second]
